"""OCR for scanned pages and images.

Provider: RapidOCR (PaddleOCR PP-OCRv5 detection + English recognition, ONNX on CPU). It is loaded lazily,
once per worker process, and only invoked for pages without a usable text layer (or for image regions
on mixed pages). Around it:

  * orientation detection (0/90/180/270) from text-box geometry + recognition confidence,
  * deskew from the median angle of detected text lines,
  * low-contrast normalisation (CLAHE) only when the image is washed out,
  * a pen-ink heuristic that labels coloured handwritten strokes,
  * detection of ink marks that OCR could not read (signatures, struck-out notes) so that they are
    flagged for review instead of being silently dropped or guessed.
"""
from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass

import cv2
import numpy as np

from ..config import get_settings
from .types import PageWarning, Segment, TransientError

log = logging.getLogger("practice_desk.ocr")


@dataclass
class OcrLine:
    box: np.ndarray  # 4x2 points
    text: str
    score: float


class OcrProvider:
    name = "base"

    def recognize(self, image: np.ndarray) -> list[OcrLine]:  # pragma: no cover - interface
        raise NotImplementedError


class RapidOcrProvider(OcrProvider):
    name = "rapidocr-ppocrv5-en"
    _engine = None
    _lock = threading.Lock()

    def _get(self):
        if RapidOcrProvider._engine is None:
            with RapidOcrProvider._lock:
                if RapidOcrProvider._engine is None:
                    try:
                        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
                    except ImportError as e:  # pragma: no cover
                        raise TransientError(f"OCR engine not installed: {e}")
                    RapidOcrProvider._engine = RapidOCR(
                        params={
                            "Global.log_level": "error",
                            "Det.ocr_version": OCRVersion.PPOCRV5,
                            "Det.model_type": ModelType.MOBILE,
                            "Rec.ocr_version": OCRVersion.PPOCRV5,
                            "Rec.model_type": ModelType.MOBILE,
                            "Rec.lang_type": LangRec.EN,
                        }
                    )
        return RapidOcrProvider._engine

    def recognize(self, image: np.ndarray) -> list[OcrLine]:
        try:
            res = self._get()(image)
        except TransientError:
            raise
        except Exception as e:  # model/runtime failure → retryable
            raise TransientError(f"OCR engine failure: {e}") from e
        if res is None or res.boxes is None:
            return []
        return [
            OcrLine(np.asarray(b, dtype=np.float32), str(t), float(s))
            for b, t, s in zip(res.boxes, res.txts, res.scores)
        ]


def get_ocr_provider() -> OcrProvider | None:
    if get_settings().ocr_provider == "none":
        return None
    return RapidOcrProvider()


# --------------------------------------------------------------------------- image helpers
def _resize_max(img: np.ndarray, max_side: int) -> tuple[np.ndarray, float]:
    h, w = img.shape[:2]
    scale = min(1.0, max_side / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return img, scale


def _rotate_quadrant(img: np.ndarray, deg: int) -> np.ndarray:
    if deg == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def _rotate_small_angle(img: np.ndarray, angle: float) -> np.ndarray:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))


def _quality(lines: list[OcrLine]) -> float:
    return sum(l.score * min(len(l.text.strip()), 40) for l in lines if len(l.text.strip()) >= 2)


def _vertical_fraction(lines: list[OcrLine]) -> float:
    if not lines:
        return 0.0
    vert = 0
    for l in lines:
        xs, ys = l.box[:, 0], l.box[:, 1]
        if (ys.max() - ys.min()) > 1.5 * (xs.max() - xs.min()):
            vert += 1
    return vert / len(lines)


def _line_angle(l: OcrLine) -> float:
    (x0, y0), (x1, y1) = l.box[0], l.box[1]
    return math.degrees(math.atan2(y1 - y0, x1 - x0))


def normalise_contrast(img: np.ndarray) -> tuple[np.ndarray, bool]:
    """CLAHE only for washed-out scans: when even the darkest ink is not dark (narrow tonal range)."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    lo, hi = np.percentile(gray, 1), np.percentile(gray, 99)
    if hi - lo >= 110:
        return img, False
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = clahe.apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR), True


def is_pen_ink(img: np.ndarray, box: tuple[int, int, int, int]) -> bool:
    """Heuristic for coloured pen strokes (measured on the fixtures and on typical scans):
    printed toner — black, grey or navy — always has very dark stroke cores (darkest 10% of ink pixels
    V < ~100), whereas ballpoint/gel ink is a saturated mid-tone whose darkest pixels stay light
    (V10 ≥ ~100, saturation ≥ 72). Text on dark filled bars is excluded by the coverage test. Black-pen handwriting
    is still OCR'd, it just isn't labelled as handwritten (documented limitation)."""
    x0, y0, x1, y1 = box
    crop = img[max(0, y0):y1, max(0, x0):x1]
    if crop.size == 0:
        return False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    v, s = hsv[:, :, 2], hsv[:, :, 1]
    ink = v < 170
    coverage = ink.mean()
    if coverage < 0.01 or coverage > 0.45 or ink.sum() < 20:
        return False
    v10 = float(np.percentile(v[ink], 10))
    s_med = float(np.median(s[ink]))
    return v10 >= 100 and s_med >= 72


def find_unread_marks(img: np.ndarray, covered: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Ink components that no OCR line covers (signatures, scribbles, struck-out notes)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    ink = ((hsv[:, :, 2] < 150) | ((hsv[:, :, 1] > 90) & (hsv[:, :, 2] < 200))).astype(np.uint8) * 255
    h, w = ink.shape
    # Remove long horizontal/vertical rules (table borders, underlines).
    for ksize in ((max(25, w // 25), 1), (1, max(25, h // 25))):
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, ksize)
        ink = cv2.subtract(ink, cv2.morphologyEx(ink, cv2.MORPH_OPEN, kernel))
    # Ignore large filled regions (header bars, logos) by removing very dense areas.
    mask = np.zeros_like(ink)
    for (x0, y0, x1, y1) in covered:
        pad = 4
        mask[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad] = 255
    ink = cv2.bitwise_and(ink, cv2.bitwise_not(mask))
    ink = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    n, _, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    marks = []
    min_w, min_h = w * 0.04, h * 0.012
    for i in range(1, n):
        x, y, cw, ch, area = stats[i]
        if cw < min_w or ch < min_h:
            continue
        if cw > 0.92 * w or ch > 0.3 * h:  # page borders / photos / filled panels
            continue
        if x < 3 or y < 3 or x + cw > w - 3 or y + ch > h - 3:  # scan edge artefacts
            continue
        fill = area / float(cw * ch)
        if fill > 0.85:  # solid blocks (dilated dense regions)
            continue
        marks.append((int(x), int(y), int(x + cw), int(y + ch)))
    return marks


@dataclass
class OcrPageResult:
    image: np.ndarray  # upright, deskewed image the boxes refer to
    segments: list[Segment]
    rotation: int
    skew: float
    mean_confidence: float | None
    warnings: list[PageWarning]


def ocr_page_image(img: np.ndarray, provider: OcrProvider) -> OcrPageResult:
    s = get_settings()
    warnings: list[PageWarning] = []
    img, scale = _resize_max(img, 2400)
    # `img` keeps true colours (for ink analysis and the viewer); `ocr_img` may be contrast-normalised.
    ocr_img, enhanced = normalise_contrast(img)

    # 1) Orientation: cheap pass on a small copy.
    small, _ = _resize_max(ocr_img, 1100)
    probe = provider.recognize(small)
    rotation = 0
    if _vertical_fraction(probe) > 0.5:
        cands = {deg: provider.recognize(_rotate_quadrant(small, deg)) for deg in (90, 270)}
        rotation = max(cands, key=lambda d: _quality(cands[d]))
    elif probe and np.mean([l.score for l in probe]) < 0.75:
        flipped = provider.recognize(_rotate_quadrant(small, 180))
        if _quality(flipped) > 1.3 * _quality(probe):
            rotation = 180
    if rotation:
        img = _rotate_quadrant(img, rotation)
        ocr_img = _rotate_quadrant(ocr_img, rotation)
        warnings.append(PageWarning("auto_rotated", "info", f"Page image was rotated {rotation}° to read it upright."))

    # 2) Full-resolution OCR, then deskew if the text lines are tilted.
    lines = provider.recognize(ocr_img)
    skew = 0.0
    angles = [_line_angle(l) for l in lines if (l.box[1][0] - l.box[0][0]) > 60]
    if len(angles) >= 5:
        med = float(np.median(angles))
        if 0.8 <= abs(med) <= 10:
            img = _rotate_small_angle(img, med)
            ocr_img = _rotate_small_angle(ocr_img, med)
            lines = provider.recognize(ocr_img)
            skew = med
            warnings.append(PageWarning("deskewed", "info", f"Page was deskewed by {med:.1f}°."))
    if enhanced:
        warnings.append(PageWarning("contrast_enhanced", "info", "Low-contrast image was normalised before OCR."))

    segments: list[Segment] = []
    covered = []
    for l in lines:
        text = l.text.strip()
        if not text:
            continue
        xs, ys = l.box[:, 0], l.box[:, 1]
        bb = (float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()))
        ibb = tuple(int(v) for v in bb)
        covered.append(ibb)
        hand = is_pen_ink(img, ibb)
        segments.append(Segment(text=text, bbox=bb, method="ocr", confidence=round(l.score, 4), handwritten=hand))

    # Handwriting warnings are produced after layout analysis (see pipeline.extract), where we know
    # whether a pen line is a margin note or a cell of a handwritten table.
    for seg in segments:
        if seg.confidence is not None and seg.confidence < s.ocr_low_confidence:
            warnings.append(PageWarning(
                "low_confidence_text", "review",
                f"OCR is unsure about this text (confidence {seg.confidence:.2f}); verify against the image.",
                seg.bbox, seg.text, seg.confidence,
            ))

    for mark in find_unread_marks(img, covered):
        warnings.append(PageWarning(
            "illegible_mark", "review",
            "Ink mark that could not be read (e.g. signature or struck-out note). Not transcribed; review the image.",
            tuple(float(v) for v in mark), None, None,
        ))

    mean_conf = round(float(np.mean([sg.confidence for sg in segments])), 4) if segments else None
    if not segments:
        warnings.append(PageWarning("no_text_found", "review", "No legible text was found on this page."))
    return OcrPageResult(img, segments, rotation, skew, mean_conf, warnings)

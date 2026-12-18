"""Turns an uploaded file into PageModels (segments with coordinates), choosing per page between the
native PDF text layer and OCR:

  native  – the page has a real text layer: use PyMuPDF spans (exact text, exact boxes, font info).
  ocr     – no usable text layer (scans, photos, PNG/JPEG): render and OCR.
  mixed   – a text layer *and* large embedded images: keep native text and add OCR text found
            in the image areas that the text layer does not already cover.
"""
from __future__ import annotations

import io
import logging
import re

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageOps

from ..config import get_settings
from ..services.storage import page_image_path
from .ocr import OcrProvider, ocr_page_image
from .types import ExtractionError, PageModel, PageWarning, Segment

log = logging.getLogger("practice_desk.reader")
VIEW_DPI = 110
VIEW_MAX_SIDE = 1500
# WebP at this quality is ~75% smaller than PNG and visually identical for document pages (PSNR > 40 dB).
VIEW_WEBP_QUALITY = 85

_BAD_GLYPH = re.compile(r"(?<=[A-Za-z])�(?=[A-Za-z])")


def _clean(text: str) -> str:
    text = _BAD_GLYPH.sub("’", text)
    return text.replace("�", "?").replace(" ", " ")


def _save_view_image(document_id: str, page_number: int, img_bgr: np.ndarray) -> str:
    h, w = img_bgr.shape[:2]
    scale = min(1.0, VIEW_MAX_SIDE / max(h, w))
    if scale < 1:
        img_bgr = cv2.resize(img_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    path = page_image_path(document_id, page_number)
    if not cv2.imwrite(str(path), img_bgr, [cv2.IMWRITE_WEBP_QUALITY, VIEW_WEBP_QUALITY]):
        raise RuntimeError("Could not write the page image")
    return str(path)


def _pix_to_bgr(pix: pymupdf.Pixmap) -> np.ndarray:
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)
    if pix.n == 4:
        return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
    if pix.n == 1:
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def native_segments(page: pymupdf.Page) -> list[Segment]:
    d = page.get_text("dict")
    out: list[Segment] = []
    for block in d.get("blocks", []):
        for line in block.get("lines", []):
            cur: Segment | None = None
            for span in line.get("spans", []):
                text = _clean(span.get("text", ""))
                if not text.strip():
                    continue
                bb = tuple(float(v) for v in span["bbox"])
                size = float(span.get("size", 0))
                bold = bool(span.get("flags", 0) & 16) or "bold" in span.get("font", "").lower()
                # Merge spans that continue the same phrase (style change mid-line); keep table cells apart.
                if cur is not None and bb[0] - cur.x1 < max(2.0, 0.6 * size) and abs(bb[1] - cur.y0) < size * 0.5:
                    sep = "" if cur.text.endswith(" ") or text.startswith(" ") else " "
                    cur.text = (cur.text + sep + text).strip()
                    cur.bbox = (cur.x0, min(cur.y0, bb[1]), bb[2], max(cur.y1, bb[3]))
                    cur.bold = cur.bold and bold
                    continue
                cur = Segment(text=text.strip(), bbox=bb, method="native", confidence=1.0, font_size=size, bold=bold)
                out.append(cur)
    return out


def _image_coverage(page: pymupdf.Page) -> float:
    area = page.rect.width * page.rect.height
    covered = 0.0
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"]) & page.rect
        if not r.is_empty:
            covered += r.width * r.height
    return min(1.0, covered / area) if area else 0.0


def read_pdf(data: bytes, document_id: str, ocr: OcrProvider | None) -> list[PageModel]:
    s = get_settings()
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:
        raise ExtractionError("unreadable_pdf", f"The PDF could not be opened; it may be damaged or truncated ({e}).")
    if doc.needs_pass:
        raise ExtractionError("encrypted_pdf", "The PDF is password-protected.")
    if doc.page_count == 0:
        raise ExtractionError("empty_pdf", "The PDF has no pages.")
    if doc.page_count > s.max_pdf_pages:
        raise ExtractionError("too_many_pages", f"The PDF has {doc.page_count} pages; the limit is {s.max_pdf_pages}.")

    pages: list[PageModel] = []
    for i in range(doc.page_count):
        try:
            page = doc[i]
            segs = native_segments(page)
        except Exception as e:
            raise ExtractionError("unreadable_page", f"Page {i + 1} could not be parsed ({e}).")
        n_chars = sum(len(sg.text.replace(" ", "")) for sg in segs)
        w, h = page.rect.width, page.rect.height
        coverage = _image_coverage(page)

        if n_chars >= s.native_text_min_chars:
            pm = PageModel(i + 1, w, h, "native", segs)
            view = _pix_to_bgr(page.get_pixmap(dpi=VIEW_DPI))
            if coverage > 0.3 and ocr is not None:
                scale = s.ocr_dpi / 72.0
                img = _pix_to_bgr(page.get_pixmap(dpi=s.ocr_dpi))
                res = ocr_page_image(img, ocr)
                if res.rotation == 0 and res.skew == 0.0:
                    added = 0
                    for sg in res.segments:
                        bb = tuple(v / scale for v in sg.bbox)
                        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
                        if any(n.x0 - 2 <= cx <= n.x1 + 2 and n.y0 - 2 <= cy <= n.y1 + 2 for n in segs):
                            continue
                        sg.bbox = bb
                        pm.segments.append(sg)
                        added += 1
                    if added:
                        pm.method = "mixed"
                        pm.ocr_confidence = res.mean_confidence
                        for wn in res.warnings:
                            if wn.code in ("low_confidence_text", "handwritten_text", "illegible_mark") and wn.bbox:
                                wn.bbox = tuple(v / scale for v in wn.bbox)
                                pm.warnings.append(wn)
            pm.image_path = _save_view_image(document_id, i + 1, view)
            pages.append(pm)
            continue

        if ocr is None:
            pm = PageModel(i + 1, w, h, "ocr", [])
            pm.warnings.append(PageWarning("ocr_unavailable", "error", "Page has no text layer and OCR is disabled."))
            pm.image_path = _save_view_image(document_id, i + 1, _pix_to_bgr(page.get_pixmap(dpi=VIEW_DPI)))
            pages.append(pm)
            continue

        img = _pix_to_bgr(page.get_pixmap(dpi=s.ocr_dpi))
        res = ocr_page_image(img, ocr)
        ih, iw = res.image.shape[:2]
        pm = PageModel(i + 1, float(iw), float(ih), "ocr", res.segments, rotation_applied=res.rotation,
                       skew_corrected=res.skew, ocr_confidence=res.mean_confidence, warnings=res.warnings)
        pm.image_path = _save_view_image(document_id, i + 1, res.image)
        pages.append(pm)
    return pages


def read_image(data: bytes, document_id: str, ocr: OcrProvider | None) -> list[PageModel]:
    s = get_settings()
    Image.MAX_IMAGE_PIXELS = s.max_image_pixels
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im)  # honour camera orientation metadata
        im = im.convert("RGB")
    except Image.DecompressionBombError:
        raise ExtractionError("image_too_large", f"Image exceeds {s.max_image_pixels:,} pixels.")
    except Exception as e:
        raise ExtractionError("unreadable_image", f"The image could not be decoded ({e}).")
    if ocr is None:
        raise ExtractionError("ocr_unavailable", "Images require OCR, which is disabled on this server.")
    img = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    res = ocr_page_image(img, ocr)
    ih, iw = res.image.shape[:2]
    pm = PageModel(1, float(iw), float(ih), "ocr", res.segments, rotation_applied=res.rotation,
                   skew_corrected=res.skew, ocr_confidence=res.mean_confidence, warnings=res.warnings)
    pm.image_path = _save_view_image(document_id, 1, res.image)
    return [pm]


def read_document(data: bytes, mime: str, document_id: str, ocr: OcrProvider | None) -> list[PageModel]:
    if mime == "application/pdf":
        return read_pdf(data, document_id, ocr)
    if mime in ("image/png", "image/jpeg"):
        return read_image(data, document_id, ocr)
    raise ExtractionError("unsupported_type", f"Unsupported type {mime}")

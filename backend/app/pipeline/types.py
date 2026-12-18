"""In-memory structures shared by the extraction stages."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Segment:
    """A run of text on a page: a native PDF span or an OCR line. bbox is in page units (x0,y0,x1,y1)."""

    text: str
    bbox: tuple[float, float, float, float]
    method: str  # native | ocr
    confidence: float | None = None
    font_size: float | None = None
    bold: bool = False
    handwritten: bool = False  # heuristic: pen-ink coloured strokes

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2

    @property
    def h(self) -> float:
        return self.bbox[3] - self.bbox[1]


@dataclass
class PageWarning:
    code: str
    severity: str
    message: str
    bbox: tuple[float, float, float, float] | None = None
    anchor_text: str | None = None
    confidence: float | None = None


@dataclass
class PageModel:
    page_number: int
    width: float
    height: float
    method: str  # native | ocr | mixed
    segments: list[Segment]
    rotation_applied: int = 0
    skew_corrected: float = 0.0
    ocr_confidence: float | None = None
    image_path: str | None = None
    warnings: list[PageWarning] = field(default_factory=list)
    # filled by layout analysis
    blocks: list[dict[str, Any]] = field(default_factory=list)
    text: str = ""

    def norm(self, bbox) -> list[float] | None:
        if bbox is None:
            return None
        x0, y0, x1, y1 = bbox
        return [
            round(max(0.0, x0 / self.width), 5),
            round(max(0.0, y0 / self.height), 5),
            round(min(1.0, x1 / self.width), 5),
            round(min(1.0, y1 / self.height), 5),
        ]


def union_bbox(boxes) -> tuple[float, float, float, float] | None:
    boxes = [b for b in boxes if b is not None]
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


class ExtractionError(Exception):
    """Permanent extraction failure (e.g. unreadable file). Not retried."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class TransientError(Exception):
    """A failure that may succeed on retry (dependency timeout, injected fault...)."""

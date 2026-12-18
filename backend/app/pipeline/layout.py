"""Layout analysis: segments → reading-order blocks.

The same algorithm runs on native PDF spans and on OCR lines:
  1. group segments into visual rows (vertical overlap),
  2. detect tables: a header row of ≥3 labels followed by rows whose cells align with the header
     columns; each cell is assigned to a header column, so header↔cell relationships survive;
     2-cell "label | amount" runs become key/value tables (e.g. tax summaries),
  3. detect side-by-side panels (e.g. SUPPLIER | REFERENCE boxes) and read the left column fully
     before the right one, instead of interleaving them line by line,
  4. everything else becomes headings / paragraphs / lines.
Every block, row, cell and line keeps its bounding box (normalised to 0..1) for provenance.
"""
from __future__ import annotations

import re
import statistics
from typing import Any

from .types import PageModel, Segment, union_bbox

NUM_RE = re.compile(r"^[\(\-–]?\s*(?:[A-Z]{3}\s*|[₹$€£]\s*)?\d[\d,]*(?:\.\d+)?\s*\)?\s*%?(?:\s*[A-Za-z]{1,6})?$")
HEADING_NUM_RE = re.compile(r"^(?:section\s+|schedule\s+[a-z0-9]+[:.]?\s*|article\s+|clause\s+)?(\d{1,2})(\.\d{1,2})*\.?\s+\S", re.I)


def is_numeric_cell(text: str) -> bool:
    t = text.strip()
    return bool(t) and bool(NUM_RE.match(t)) and any(ch.isdigit() for ch in t)


def _has_digit(text: str) -> bool:
    return any(ch.isdigit() for ch in text)


# --------------------------------------------------------------------------- rows
def group_rows(segments: list[Segment]) -> list[list[Segment]]:
    rows: list[dict[str, Any]] = []
    for seg in sorted(segments, key=lambda s: (s.cy, s.x0)):
        best, best_ov = None, 0.0
        for r in rows[-4:]:
            ov = min(r["y1"], seg.y1) - max(r["y0"], seg.y0)
            frac = ov / max(1e-6, min(seg.h, r["y1"] - r["y0"]))
            if frac > best_ov:
                best, best_ov = r, frac
        same_ink = best is not None and all(o.handwritten == seg.handwritten for o in best["segs"])
        if best is not None and best_ov >= 0.45 and same_ink and not any(_x_overlap(seg, o) > 0.5 for o in best["segs"]):
            best["segs"].append(seg)
            best["y0"] = min(best["y0"], seg.y0)
            best["y1"] = max(best["y1"], seg.y1)
        else:
            rows.append({"segs": [seg], "y0": seg.y0, "y1": seg.y1})
    out = [sorted(r["segs"], key=lambda s: s.x0) for r in rows]
    out.sort(key=lambda r: min(s.y0 for s in r))
    return out


def _x_overlap(a: Segment, b: Segment) -> float:
    ov = min(a.x1, b.x1) - max(a.x0, b.x0)
    return max(0.0, ov) / max(1e-6, min(a.x1 - a.x0, b.x1 - b.x0))


def _row_bbox(row: list[Segment]):
    return union_bbox([s.bbox for s in row])


# --------------------------------------------------------------------------- tables
def _column_bounds(header: list[Segment], page_w: float) -> list[tuple[float, float]]:
    bounds = []
    for j, h in enumerate(header):
        left = 0.0 if j == 0 else (header[j - 1].x1 + h.x0) / 2
        right = page_w if j == len(header) - 1 else (h.x1 + header[j + 1].x0) / 2
        bounds.append((left, right))
    return bounds


def _assign(row: list[Segment], bounds: list[tuple[float, float]]) -> dict[int, list[Segment]] | None:
    cells: dict[int, list[Segment]] = {}
    for seg in row:
        best, best_ov = None, 0.0
        for j, (l, r) in enumerate(bounds):
            ov = min(r, seg.x1) - max(l, seg.x0)
            if ov > best_ov:
                best, best_ov = j, ov
        if best is None:
            return None
        cells.setdefault(best, []).append(seg)
    return cells


def _looks_like_header(row: list[Segment]) -> bool:
    if len(row) < 3:
        return False
    texty = sum(1 for s in row if not is_numeric_cell(s.text) and len(s.text) <= 40)
    return texty / len(row) >= 0.75 and sum(len(s.text) for s in row) / len(row) < 30


def _fits(cells: dict[int, list[Segment]] | None, row: list[Segment], ncols: int) -> bool:
    if cells is None or len(row) < 2:
        return False
    if any(len(v) > 1 for v in cells.values()) and len(cells) < 0.5 * ncols:
        return False
    return len(cells) >= min(3, ncols) or (ncols <= 3 and len(cells) >= 2)


def _row_payload(page: PageModel, header_texts: list[str], cells: dict[int, list[Segment]], row: list[Segment]) -> dict:
    vals, boxes, confs = [], [], []
    for j in range(len(header_texts)):
        segs = cells.get(j, [])
        vals.append(" ".join(s.text for s in segs) if segs else None)
        boxes.append(page.norm(union_bbox([s.bbox for s in segs])) if segs else None)
        confs.append(min((s.confidence for s in segs if s.confidence is not None), default=None) if segs else None)
    return {
        "cells": vals,
        "cell_boxes": boxes,
        "cell_conf": confs,
        "bbox": page.norm(_row_bbox(row)),
        "method": row[0].method,
        "handwritten": any(s.handwritten for s in row),
    }


def detect_tables(page: PageModel, rows: list[list[Segment]]) -> tuple[list[dict], set[int]]:
    used: set[int] = set()
    tables: list[dict] = []
    pitches = [rows[i + 1][0].y0 - rows[i][0].y0 for i in range(len(rows) - 1)]
    typical = statistics.median(pitches) if pitches else 20.0
    i = 0
    while i < len(rows):
        row = rows[i]
        if not _looks_like_header(row):
            i += 1
            continue
        header = row
        bounds = _column_bounds(header, page.width)
        body: list[tuple[int, dict[int, list[Segment]]]] = []
        j = i + 1
        last_y = max(s.y1 for s in header)
        while j < len(rows):
            r = rows[j]
            gap = min(s.y0 for s in r) - last_y
            if gap > max(3.5 * typical, 4 * statistics.median([s.h for s in r])):
                break
            cells = _assign(r, bounds)
            dense = cells is not None and len(r) >= 3 and len(cells) >= 0.75 * len(header)
            if _fits(cells, r, len(header)) and (any(_has_digit(s.text) for s in r) or dense):
                body.append((j, cells))
                last_y = max(s.y1 for s in r)
                j += 1
                continue
            # wrapped text continuing the previous row's text cell
            if body and len(r) == 1 and cells and not _has_digit(r[0].text) and gap < 0.8 * typical:
                prev_cells = body[-1][1]
                col = next(iter(cells))
                inside = r[0].x0 >= bounds[col][0] - 0.01 * page.width and r[0].x1 <= bounds[col][1] + 0.01 * page.width
                if inside and col in prev_cells and not is_numeric_cell(prev_cells[col][0].text):
                    prev_cells[col].append(r[0])
                    last_y = max(s.y1 for s in r)
                    j += 1
                    continue
            break
        if len(body) >= 2:
            header_texts = [s.text for s in header]
            payload_rows = [_row_payload(page, header_texts, cells, rows[k]) for k, cells in body]
            all_rows = [header] + [rows[k] for k, _ in body]
            tables.append({
                "type": "table",
                "header": header_texts,
                "header_boxes": [page.norm(s.bbox) for s in header],
                "rows": payload_rows,
                "bbox": page.norm(union_bbox([_row_bbox(r) for r in all_rows])),
                "y0": min(s.y0 for s in header),
            })
            used.update([i] + [k for k, _ in body])
            i = j
        else:
            i += 1

    # key/value tables: ≥2 consecutive 2-cell rows "label | number"
    i = 0
    while i < len(rows):
        if i in used:
            i += 1
            continue
        run = []
        j = i
        while j < len(rows) and j not in used and len(rows[j]) == 2 and is_numeric_cell(rows[j][1].text) \
                and not is_numeric_cell(rows[j][0].text) and rows[j][1].x0 - rows[j][0].x1 > page.width * 0.08:
            run.append(j)
            j += 1
        if len(run) >= 2:
            hdr_idx = i - 1 if i - 1 >= 0 and (i - 1) not in used and len(rows[i - 1]) == 2 \
                and not any(is_numeric_cell(s.text) for s in rows[i - 1]) else None
            header = [s.text for s in rows[hdr_idx]] if hdr_idx is not None else ["Item", "Amount"]
            payload = []
            for k in run:
                a, b = rows[k]
                payload.append({
                    "cells": [a.text, b.text],
                    "cell_boxes": [page.norm(a.bbox), page.norm(b.bbox)],
                    "cell_conf": [a.confidence, b.confidence],
                    "bbox": page.norm(_row_bbox(rows[k])),
                    "method": a.method,
                    "handwritten": a.handwritten or b.handwritten,
                })
            members = ([hdr_idx] if hdr_idx is not None else []) + run
            tables.append({
                "type": "table",
                "kind": "key_value",
                "header": header,
                "header_boxes": [page.norm(s.bbox) for s in rows[hdr_idx]] if hdr_idx is not None else None,
                "rows": payload,
                "bbox": page.norm(union_bbox([_row_bbox(rows[k]) for k in members])),
                "y0": min(s.y0 for s in rows[members[0]]),
            })
            used.update(members)
            i = j
        else:
            i += 1
    return tables, used


# --------------------------------------------------------------------------- text blocks
def _line(page: PageModel, segs: list[Segment]) -> dict:
    return {
        "text": " ".join(s.text for s in segs),
        "bbox": page.norm(union_bbox([s.bbox for s in segs])),
        "conf": min((s.confidence for s in segs if s.confidence is not None), default=None),
        "handwritten": any(s.handwritten for s in segs),
        "method": segs[0].method,
        "bold": all(s.bold for s in segs),
        "size": max((s.font_size or s.h * 0.8) for s in segs),
        "y0": min(s.y0 for s in segs),
        "y1": max(s.y1 for s in segs),
        "x0": min(s.x0 for s in segs),
    }


def _row_kind(row: list[Segment], mid: float, page_w: float) -> str:
    if any(s.x0 < mid - 0.02 * page_w and s.x1 > mid + 0.02 * page_w for s in row):
        return "full"
    left = [s for s in row if s.x1 <= mid + 0.02 * page_w]
    right = [s for s in row if s.x0 >= mid - 0.06 * page_w]
    if left and right:
        return "two"
    return "left" if left else "right"


def _heading_level(line: dict, body_size: float) -> int | None:
    text = line["text"].strip()
    if len(text) > 90 or len(text) < 2 or line["handwritten"]:
        return None
    if line["method"] == "native":
        if line["size"] >= body_size * 1.35:
            return 1
        if line["bold"] and HEADING_NUM_RE.match(text):
            return 1 if re.match(r"^\d{1,2}\.?\s", text) else 2
        if line["bold"] and line["size"] >= body_size * 1.05 and not text.endswith("."):
            return 2
        return None
    # OCR: no font info — rely on relative line height and numbering patterns
    if line["size"] >= body_size * 1.45 and len(text) < 60:
        return 1
    m = HEADING_NUM_RE.match(text)
    if m and len(text) < 70 and not text.endswith(".") and not _has_digit(text[m.end() - 1:][:3] or "x"):
        return 1 if re.match(r"^\d{1,2}\.?\s", text) else 2
    return None


def analyse_page(page: PageModel) -> None:
    """Populate page.blocks and page.text in reading order."""
    segs = [s for s in page.segments if s.text.strip()]
    if not segs:
        page.blocks, page.text = [], ""
        return
    rows = group_rows(segs)
    tables, used = detect_tables(page, rows)
    sizes = [s.font_size or s.h * 0.8 for s in segs]
    body_size = statistics.median(sizes) if sizes else 10.0
    mid = page.width / 2

    blocks: list[dict] = list(tables)
    rest = [(k, r) for k, r in enumerate(rows) if k not in used]

    # side-by-side panels
    i = 0
    consumed: set[int] = set()
    while i < len(rest):
        if _row_kind(rest[i][1], mid, page.width) != "two":
            i += 1
            continue
        kinds = []
        j = i
        while j < len(rest) and _row_kind(rest[j][1], mid, page.width) != "full":
            if j > i:
                gap = min(s.y0 for s in rest[j][1]) - max(s.y1 for s in rest[j - 1][1])
                if gap > 3 * statistics.median([s.h for s in rest[j][1]]):
                    break
            kinds.append(_row_kind(rest[j][1], mid, page.width))
            j += 1
        if kinds.count("two") >= 2:
            left_lines, right_lines = [], []
            for k in range(i, j):
                row = rest[k][1]
                l = [s for s in row if s.x1 <= mid + 0.02 * page.width]
                r = [s for s in row if s not in l]
                if l:
                    left_lines.append(_line(page, l))
                if r:
                    right_lines.append(_line(page, r))
                consumed.add(k)
            all_segs = [s for k in range(i, j) for s in rest[k][1]]
            blocks.append({
                "type": "columns",
                "columns": [{"lines": left_lines}, {"lines": right_lines}],
                "bbox": page.norm(union_bbox([s.bbox for s in all_segs])),
                "y0": min(s.y0 for s in all_segs),
            })
            i = j
        else:
            i += 1

    # headings / paragraphs / lines
    para: list[dict] = []

    def flush():
        if not para:
            return
        blocks.append({
            "type": "paragraph",
            "text": " ".join(l["text"] for l in para),
            "lines": para.copy(),
            "bbox": page.norm(union_bbox([tuple(_denorm(page, l["bbox"])) for l in para])),
            "y0": para[0]["y0"],
        })
        para.clear()

    text_w = max(s.x1 for s in segs) - min(s.x0 for s in segs)
    for k, (_, row) in enumerate(rest):
        if k in consumed:
            flush()
            continue
        line = _line(page, row)
        line_w = max(s.x1 for s in row) - line["x0"]
        level = _heading_level(line, body_size)
        if level:
            flush()
            blocks.append({"type": "heading", "level": level, "text": line["text"], "bbox": line["bbox"],
                           "y0": line["y0"], "conf": line["conf"], "method": line["method"]})
            continue
        if para:
            prev = para[-1]
            gap = line["y0"] - prev["y1"]
            lh = max(1.0, prev["y1"] - prev["y0"])
            same_style = prev["handwritten"] == line["handwritten"] and abs(prev["x0"] - line["x0"]) < 0.04 * page.width
            wrapped = prev.get("w", 0) > 0.6 * text_w  # previous line ran to the margin → text continues
            if not (gap < 0.9 * lh and same_style and wrapped and len(row) == 1):
                flush()
        line["w"] = line_w
        para.append(line)
        if len(row) > 1:  # multi-cell non-table row: keep as its own line
            flush()
    flush()

    for w in page.warnings:
        if w.code == "illegible_mark" and w.bbox:
            blocks.append({"type": "flag", "code": w.code, "text": "[illegible mark — flagged for review]",
                           "bbox": page.norm(w.bbox), "y0": w.bbox[1]})

    blocks.sort(key=lambda b: b["y0"])
    for b in blocks:
        b.pop("y0", None)
        for l in b.get("lines", []) or []:
            for key in ("y0", "y1", "x0", "size", "bold", "w"):
                l.pop(key, None)
        for col in b.get("columns", []) or []:
            for l in col["lines"]:
                for key in ("y0", "y1", "x0", "size", "bold"):
                    l.pop(key, None)
    page.blocks = blocks
    page.text = render_text(blocks, page.method != "native")


def _denorm(page: PageModel, nb):
    return (nb[0] * page.width, nb[1] * page.height, nb[2] * page.width, nb[3] * page.height)


def _mark(text: str | None, conf: float | None, hand: bool, ocr: bool) -> str:
    if text is None:
        return ""
    if hand:
        return f"[handwritten: {text}]"
    if ocr and conf is not None and conf < 0.8:
        return f"[unclear: {text}]"
    return text


def render_text(blocks: list[dict], ocr: bool) -> str:
    out: list[str] = []
    for b in blocks:
        t = b["type"]
        if t == "heading":
            out.append(("# " if b["level"] == 1 else "## ") + b["text"])
        elif t == "paragraph":
            out.append(" ".join(_mark(l["text"], l["conf"], l["handwritten"], ocr) for l in b["lines"]))
        elif t == "columns":
            for ci, col in enumerate(b["columns"]):
                if col["lines"]:
                    out.append("\n".join(_mark(l["text"], l["conf"], l["handwritten"], ocr) for l in col["lines"]))
        elif t == "table":
            hdr = [h or "" for h in b["header"]]
            out.append("| " + " | ".join(hdr) + " |")
            out.append("|" + "---|" * len(hdr))
            for r in b["rows"]:
                cells = [
                    _mark(c, cf, False, ocr) if c is not None else ""
                    for c, cf in zip(r["cells"], r.get("cell_conf") or [None] * len(r["cells"]))
                ]
                if r.get("handwritten"):
                    cells = [f"✎ {c}" if c else c for c in cells]
                out.append("| " + " | ".join(cells) + " |")
        elif t == "flag":
            out.append(b["text"])
        out.append("")
    return "\n".join(out).strip()

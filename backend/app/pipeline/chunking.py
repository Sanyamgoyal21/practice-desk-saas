"""Evidence chunking.

Chunks follow the document's own structure so retrieval can match a specific clause or table rows
rather than a whole page:
  clause      – a numbered sub-heading and its text (e.g. "13.2 Operative requirement ...")
  paragraph   – free text without headings (split at sentence boundaries when long)
  kv_panel    – side-by-side party/reference panels
  table_rows  – up to N rows of a table, always with the header repeated
  totals      – key/value summary tables
Each chunk keeps: page, section path ("13. Schedule C ... > 13.2 Operative requirement"), the exact
lines it came from (bbox per line, for highlighting) and a context string (its parent section) that is
returned with the citation. Running headers/footers repeated on every page are excluded.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .structure import Structured
from .types import PageModel

TABLE_ROWS_PER_CHUNK = 12
MAX_CLAUSE_CHARS = 1600


@dataclass
class Chunk:
    chunk_type: str
    page: int
    section_path: str
    text: str
    line_refs: list[dict] = field(default_factory=list)
    context_text: str = ""
    search_text: str = ""
    h1: str | None = None

    @property
    def bbox(self):
        boxes = [r["bbox"] for r in self.line_refs if r.get("bbox")]
        if not boxes:
            return None
        return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _norm_boiler(t: str) -> str:
    return re.sub(r"\d+", "#", t.strip().lower())


def boilerplate_keys(pages: list[PageModel]) -> set[str]:
    if len(pages) < 2:
        return set()
    seen: dict[str, set[int]] = {}
    for pm in pages:
        for b in pm.blocks:
            lines = b.get("lines") or ([{"text": b["text"], "bbox": b["bbox"]}] if b.get("text") else [])
            for l in lines:
                bb = l.get("bbox")
                if not bb:
                    continue
                if bb[1] < 0.12 or bb[3] > 0.9:
                    seen.setdefault(_norm_boiler(l["text"]), set()).add(pm.page_number)
    need = max(2, int(0.5 * len(pages)))
    return {k for k, v in seen.items() if len(v) >= need}


def _split_sentences(text: str, limit: int) -> list[str]:
    parts = re.split(r"(?<=[.;:])\s+", text)
    out, cur = [], ""
    for p in parts:
        if len(cur) + len(p) + 1 > limit and cur:
            out.append(cur.strip())
            cur = ""
        cur += " " + p
    if cur.strip():
        out.append(cur.strip())
    return out


def build_chunks(pages: list[PageModel], st: Structured, filename: str) -> list[Chunk]:
    boiler = boilerplate_keys(pages)
    chunks: list[Chunk] = []
    seen_texts: set[str] = set()
    title = st.title
    h1: str | None = None
    h2: str | None = None
    buf_lines: list[dict] = []
    buf_page = None

    def path() -> str:
        return " > ".join(x for x in (h1, h2) if x)

    def add(chunk: Chunk):
        key = re.sub(r"\s+", " ", chunk.text.strip().lower())
        if not key or key in seen_texts:
            return  # identical panels repeated on continuation pages
        seen_texts.add(key)
        chunk.h1 = h1
        chunks.append(chunk)

    def flush():
        nonlocal buf_lines, buf_page
        if buf_lines:
            text = "\n".join(l["text"] for l in buf_lines)
            ctype = "clause" if h2 else "paragraph"
            if len(text) > MAX_CLAUSE_CHARS:
                for piece in _split_sentences(text, MAX_CLAUSE_CHARS):
                    refs = [l for l in buf_lines if l["text"][:30] in piece] or buf_lines
                    add(Chunk(ctype, buf_page, path(), piece, [{"page": buf_page, "bbox": l["bbox"], "text": l["text"]} for l in refs]))
            else:
                add(Chunk(ctype, buf_page, path(), text, [{"page": buf_page, "bbox": l["bbox"], "text": l["text"]} for l in buf_lines]))
        buf_lines, buf_page = [], None

    for pm in pages:
        flush()
        for b in pm.blocks:
            t = b["type"]
            if t == "heading":
                txt = b["text"].strip()
                if _norm_boiler(txt) in boiler or (title and txt == title):
                    continue
                flush()
                if b["level"] == 1:
                    h1, h2 = txt, None
                else:
                    h2 = txt
                    buf_page = pm.page_number
                    buf_lines.append({"text": txt, "bbox": b["bbox"]})
            elif t == "paragraph":
                lines = [l for l in b["lines"] if _norm_boiler(l["text"]) not in boiler]
                if not lines:
                    continue
                if buf_page is not None and buf_page != pm.page_number:
                    flush()
                buf_page = pm.page_number
                for l in lines:
                    txt = l["text"] if not l.get("handwritten") else f"[handwritten] {l['text']}"
                    buf_lines.append({"text": txt, "bbox": l["bbox"]})
                if not h2:
                    flush()  # free paragraphs are their own chunks
            elif t == "columns":
                flush()
                refs, parts = [], []
                for col in b["columns"]:
                    for l in col["lines"]:
                        if _norm_boiler(l["text"]) in boiler:
                            continue
                        parts.append(l["text"])
                        refs.append({"page": pm.page_number, "bbox": l["bbox"], "text": l["text"]})
                if parts:
                    add(Chunk("kv_panel", pm.page_number, path(), "\n".join(parts), refs))
            elif t == "table":
                flush()
                header = [h or "" for h in b["header"]]
                rows = b["rows"]
                kind = "totals" if b.get("kind") == "key_value" else "table_rows"
                for start in range(0, len(rows), TABLE_ROWS_PER_CHUNK):
                    group = rows[start:start + TABLE_ROWS_PER_CHUNK]
                    lines_txt = []
                    for r in group:
                        cells = [f"{h}: {c}" for h, c in zip(header, r["cells"]) if c]
                        prefix = "[handwritten] " if r.get("handwritten") else ""
                        lines_txt.append(prefix + "; ".join(cells))
                    text = " | ".join(header) + "\n" + "\n".join(lines_txt)
                    refs = [{"page": pm.page_number, "bbox": r["bbox"], "text": "; ".join(c or "" for c in r["cells"])} for r in group]
                    add(Chunk(kind, pm.page_number, path(), text, refs))
        flush()

    # ---- context: parent section text (clauses) or document summary (tables/panels)
    parties = "; ".join(
        f"{p.role.replace('_', ' ')}: {p.name}" + (f" (GSTIN {p.gstin})" if p.gstin else "")
        for p in st.parties if p.name
    )
    doc_head = f"{filename}" + (f" — {title}" if title else "") + f" [{st.doc_type}]"
    by_section: dict[str, list[Chunk]] = {}
    for c in chunks:
        if c.h1:
            by_section.setdefault(c.h1, []).append(c)
    for c in chunks:
        if c.chunk_type in ("clause", "paragraph") and c.h1:
            sib = by_section.get(c.h1, [])
            ctx = c.h1 + "\n" + "\n".join(s.text for s in sib if s.chunk_type in ("clause", "paragraph"))
            c.context_text = ctx[:2200]
        else:
            c.context_text = (doc_head + ("\nParties — " + parties if parties else ""))[:1200]
        meta = doc_head
        if c.chunk_type in ("table_rows", "kv_panel", "totals") and parties:
            meta += " | " + parties
        c.search_text = f"{meta}\n{c.section_path}\n{c.text}".strip()
    return chunks

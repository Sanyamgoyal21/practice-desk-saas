"""Structured data from the analysed pages: document type, parties (with roles), invoice fields,
line items, totals, reconciliation and review warnings.

Principles
  * Layout-driven and label-driven, never fixture-driven: section labels ("SUPPLIER", "BILL TO",
    "CONSIGNEE"...), key/value labels ("Invoice No", "Legal name", "GSTIN"...) and header synonyms
    ("Qty", "Rate", "Unit price", "Taxable"...) are matched generically.
  * Every value keeps page + bbox + the verbatim source line (anchor) + method + confidence.
  * Missing stays None (never 0). Unparseable numbers become None plus a review warning.
  * Printed totals are kept as printed; mismatches are reported, never corrected.
  * Roles are never merged: a seller is not assumed to be the manufacturer or GST registrant.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .layout import is_numeric_cell
from .types import PageModel

# --------------------------------------------------------------------------- helpers
MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
DATE_PATTERNS = [
    (re.compile(rf"\b(\d{{1,2}})[\s\-/.]+({MONTHS})[a-z]*[\s\-/.,]+(\d{{4}})\b", re.I), "dmy_text"),
    (re.compile(rf"\b({MONTHS})[a-z]*\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I), "mdy_text"),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "iso"),
    (re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b"), "dmy_num"),
]
NUM_TOKEN = re.compile(r"\(?-?\s*\d[\d,]*(?:\.\d+)?\)?")
GSTIN_STRICT = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def parse_number(text: str | None) -> float | None:
    if text is None:
        return None
    t = text.strip()
    if not t:
        return None
    neg = t.startswith("(") and t.endswith(")") or t.startswith("-") or t.startswith("–")
    t = re.sub(r"^[A-Za-z₹$€£\s]{0,4}", "", t.replace("–", "-"))
    m = re.match(r"^[\(\-\s]*(\d[\d,]*(?:\.\d+)?)\)?\s*%?\s*([A-Za-z]{0,6})$", t)
    if not m:
        return None
    try:
        v = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return -v if neg else v


def parse_qty(text: str | None) -> tuple[float | None, str | None, bool]:
    """'45 KG' → (45, 'KG', ok). Returns ok=False if text present but not a quantity."""
    if text is None or not text.strip():
        return None, None, True
    m = re.match(r"^\s*(-?\d[\d,]*(?:\.\d+)?)\s*([A-Za-z]{1,8})?\s*$", text)
    if not m:
        return None, None, False
    return float(m.group(1).replace(",", "")), (m.group(2) or None), True


def find_date(text: str) -> tuple[str, str] | None:
    for rx, kind in DATE_PATTERNS:
        m = rx.search(text)
        if not m:
            continue
        try:
            if kind == "dmy_text":
                d = datetime.strptime(f"{m.group(1)} {m.group(2)[:3]} {m.group(3)}", "%d %b %Y")
            elif kind == "mdy_text":
                d = datetime.strptime(f"{m.group(2)} {m.group(1)[:3]} {m.group(3)}", "%d %b %Y")
            elif kind == "iso":
                d = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            else:
                d = datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        return d.date().isoformat(), m.group(0)
    return None


def fmt(v: float | None) -> str:
    return "—" if v is None else f"{v:,.2f}"


# --------------------------------------------------------------------------- outputs
@dataclass
class Field:
    group: str
    name: str
    value: str | None
    numeric_value: float | None
    page: int | None
    bbox: list[float] | None
    anchor: str | None
    method: str
    confidence: float | None


@dataclass
class Party:
    role: str
    name: str | None
    gstin: str | None
    page: int | None
    bbox: list[float] | None
    anchor: str | None
    method: str
    confidence: float | None


@dataclass
class Item:
    row_index: int
    page: int
    bbox: list[float] | None
    sku: str | None = None
    description: str | None = None
    hsn: str | None = None
    quantity: float | None = None
    uom: str | None = None
    unit_price: float | None = None
    tax_rate: str | None = None
    amount: float | None = None
    raw_cells: dict[str, Any] = field(default_factory=dict)
    method: str = "native"
    confidence: float | None = None


@dataclass
class Warn:
    code: str
    severity: str
    message: str
    page: int | None = None
    bbox: list[float] | None = None
    anchor: str | None = None
    confidence: float | None = None


@dataclass
class Structured:
    doc_type: str
    title: str | None
    fields: list[Field]
    parties: list[Party]
    items: list[Item]
    tables: list[dict]
    warnings: list[Warn]
    reconciliation: dict[str, Any]

    def to_dict(self) -> dict:
        return {
            "doc_type": self.doc_type,
            "title": self.title,
            "fields": [asdict(f) for f in self.fields],
            "parties": [asdict(p) for p in self.parties],
            "items": [asdict(i) for i in self.items],
            "tables": self.tables,
            "warnings": [asdict(w) for w in self.warnings],
            "reconciliation": self.reconciliation,
        }


# --------------------------------------------------------------------------- line stream
@dataclass
class Line:
    text: str
    page: int
    bbox: list[float] | None
    conf: float | None
    method: str
    handwritten: bool
    section: str | None  # most recent section label (e.g. "SUPPLIER / BILLED FROM")
    in_columns: bool = False


def _is_label(text: str) -> bool:
    t = text.strip()
    letters = [c for c in t if c.isalpha()]
    if not letters or len(t) > 45 or ":" in t:
        return False
    return sum(c.isupper() for c in letters) / len(letters) > 0.8 and not any(ch.isdigit() for ch in t)


def line_stream(pages: list[PageModel]) -> list[Line]:
    out: list[Line] = []
    for pm in pages:
        section = None
        for b in pm.blocks:
            t = b["type"]
            if t == "heading":
                section = b["text"] if _is_label(b["text"]) else section
                out.append(Line(b["text"], pm.page_number, b["bbox"], b.get("conf"), b.get("method", pm.method), False, section))
            elif t == "paragraph":
                for l in b["lines"]:
                    if _is_label(l["text"]):
                        section = l["text"]
                    out.append(Line(l["text"], pm.page_number, l["bbox"], l["conf"], l["method"], l["handwritten"], section))
            elif t == "columns":
                for col in b["columns"]:
                    csec = None
                    for l in col["lines"]:
                        if _is_label(l["text"]):
                            csec = l["text"]
                        out.append(Line(l["text"], pm.page_number, l["bbox"], l["conf"], l["method"], l["handwritten"], csec, True))
            elif t == "table" and b.get("kind") == "key_value":
                for r in b["rows"]:
                    out.append(Line(f"{r['cells'][0]}: {r['cells'][1]}", pm.page_number, r["bbox"],
                                    min([c for c in r["cell_conf"] if c is not None], default=None), r["method"],
                                    r.get("handwritten", False), section))
    return out


# --------------------------------------------------------------------------- doc type
def classify(pages: list[PageModel], item_tables: int, max_table_rows: int) -> tuple[str, str | None]:
    title = None
    head_text = ""
    for b in pages[0].blocks[:6]:
        if b["type"] == "heading" and title is None:
            title = b["text"]
        head_text += " " + (b.get("text") or "")
    if title is None:
        for b in pages[0].blocks:
            if b.get("text"):
                title = b["text"][:120]
                break
    first = (head_text + " " + pages[0].text[:1500]).lower()
    tl = (title or "").lower()
    if "credit note" in first:
        return "credit_note", title
    if "debit note" in first:
        return "debit_note", title
    if "registration" in first and "gstin" in first and ("legal name" in first or "registrant" in first):
        return "gst_registration", title
    if "register" in tl and max_table_rows >= 10:
        return "register", title
    if "agreement" in tl or "contract" in tl:
        return "agreement", title
    if "notice" in tl:
        return "notice", title
    if item_tables and re.search(r"invoice|bill|challan|receipt", first):
        return "invoice", title
    if item_tables:
        return "invoice", title
    return "other", title


# --------------------------------------------------------------------------- column mapping
HEADER_MAP = [
    ("hsn", re.compile(r"\b(hsn|sac)\b", re.I)),
    ("tax_amount", re.compile(r"(tax|gst|igst|vat)\s*(amt|amount|inr|value)", re.I)),
    ("tax_rate", re.compile(r"^(gst|igst|cgst|sgst|vat|tax)\s*(%|rate)?$|(tax|gst|vat)\s*%", re.I)),
    ("quantity", re.compile(r"\b(qty|quantity|units|nos|pcs)\b", re.I)),
    ("uom", re.compile(r"^(uom|unit)$", re.I)),
    ("unit_price", re.compile(r"unit\s*price|\brate\b|\bprice\b|unit\s*cost|\bmrp\b", re.I)),
    ("amount", re.compile(r"amount|taxable|\btotal\b|\bvalue\b|\bnet\b|\bgross\b", re.I)),
    ("sku", re.compile(r"^(sku|item\s*code|code|part\s*(no\.?|number)|product\s*code|item\s*#|s\.?\s*no\.?)$", re.I)),
    ("description", re.compile(r"desc|particular|goods|\bitem\b|product|service|details", re.I)),
]


def map_header(header: list[str]) -> dict[int, str]:
    out: dict[int, str] = {}
    taken: set[str] = set()
    for j, h in enumerate(header):
        h = (h or "").strip()
        for name, rx in HEADER_MAP:
            if name in taken:
                continue
            if rx.search(h):
                out[j] = name
                taken.add(name)
                break
    return out


def is_item_table(t: dict) -> bool:
    if t.get("kind") == "key_value":
        return False
    roles = set(map_header(t["header"]).values())
    return "amount" in roles and bool(roles & {"description", "quantity", "unit_price"})


# --------------------------------------------------------------------------- extraction
SECTION_ROLES = [
    ("seller", re.compile(r"supplier|seller|vendor|billed\s+from|bill\s+from|sold\s+by|issued\s+by|service\s+provider|^from$", re.I)),
    ("bill_to", re.compile(r"bill(ed)?\s+to|buyer|customer|invoice\s+to|sold\s+to|recipient", re.I)),
    ("ship_to", re.compile(r"ship(ped)?\s+to|consignee|deliver(y)?\s+to|delivery\s+address", re.I)),
    ("gst_registrant", re.compile(r"registrant|taxpayer|registration\s+details", re.I)),
]
KV_ROLE = [
    ("manufacturer", re.compile(r"^\s*(manufacturer|manufactured\s+by|made\s+by)\s*[:\-]\s*(.+)$", re.I)),
    ("seller", re.compile(r"^\s*(supplier|seller|vendor|sold\s+by)\s*[:\-]\s*(.+)$", re.I)),
    ("bill_to", re.compile(r"^\s*(bill\s+to|buyer|customer)\s*[:\-]\s*(.+)$", re.I)),
]
NAME_LABEL = re.compile(r"^\s*(legal\s+name|name|company(\s+name)?|business\s+name|registered\s+name)\s*[:\-]\s*(.+)$", re.I)
GSTIN_LABEL = re.compile(r"\b(gstin|gst\s*(?:no\.?|number|reg(?:istration)?\.?\s*no\.?))\b[^:]*[:\-]\s*([A-Z0-9][A-Z0-9\-]{5,})", re.I)
TRADE_LABEL = re.compile(r"^\s*trade\s+name\s*[:\-]\s*(.+)$", re.I)

INVNO_LABEL = re.compile(
    r"\b(invoice\s*(?:no\.?|number|#)|inv\.?\s*no\.?|bill\s*(?:no\.?|number)|document\s*no\.?|doc(?:ument)?\s*#|"
    r"credit\s*note\s*(?:no\.?|number)|debit\s*note\s*(?:no\.?|number)|voucher\s*no\.?)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/.]*)",
    re.I,
)
INVNO_TITLE = re.compile(r"^\s*(?:tax\s+)?(?:invoice|bill|credit\s+note)\s+(?:no\.?\s*)?([A-Z0-9]+(?:[\-/][A-Z0-9]+)+|[A-Z]*\d[A-Z0-9]*)\b", re.I)
ORIG_LABEL = re.compile(r"original\s+invoice\s*(?:no\.?|ref(?:erence)?\.?)?\s*[:#]\s*([A-Z0-9][A-Z0-9\-/]*)", re.I)
PO_LABEL = re.compile(r"\b(?:po|purchase\s+order|purchase\s+reference)\b[^:]*?[:#]?\s*([A-Z0-9]+[\-/][A-Z0-9\-/]+|[A-Z]{1,4}-?\d+)", re.I)
DATE_LABEL = re.compile(r"\b(invoice\s+date|date\s+of\s+issue|bill\s+date|issue\s+date|doc\s+date|date)\b\s*[:\-]?\s*", re.I)
CURRENCY_LABEL = re.compile(r"\bcurrency\s*[:\-]?\s*([A-Z]{3})\b", re.I)
CURRENCY_HINTS = [("INR", re.compile(r"\bINR\b|₹|\bRs\.?\s*\d")), ("USD", re.compile(r"\bUSD\b|US\$")),
                  ("EUR", re.compile(r"\bEUR\b|€")), ("GBP", re.compile(r"\bGBP\b|£"))]

TOTAL_LABELS = [
    ("page_subtotal", re.compile(r"page\s+sub\s*-?\s*total", re.I)),
    ("subtotal", re.compile(r"\bsub\s*-?\s*total\b|net\s+taxable\s+value|\btaxable\s+value|total\s+taxable|total\s+before\s+tax|net\s+amount", re.I)),
    ("total", re.compile(r"amount\s+due|grand\s+total|total\s+due|invoice\s+total|printed\s+total|total\s+amount|balance\s+due|amount\s+payable|^\s*total\b", re.I)),
    ("tax", re.compile(r"\b(igst|cgst|sgst|utgst|gst|vat|tax)\b(?!able)", re.I)),
    ("charges", re.compile(r"handling|freight|shipping|carriage|delivery\s+charge|packing|round(?:ing)?\s*off", re.I)),
]


def _first_number_after(text: str, start: int) -> tuple[float | None, str | None]:
    for m in NUM_TOKEN.finditer(text, start):
        raw = m.group(0)
        v = parse_number(raw)
        if v is not None:
            # ignore percentages like "18%"
            end = m.end()
            if end < len(text) and text[end:end + 1] == "%":
                continue
            return v, raw
    return None, None


def extract_structured(pages: list[PageModel]) -> Structured:
    warnings: list[Warn] = []
    fields: list[Field] = []
    parties: list[Party] = []
    lines = line_stream(pages)

    # ---- tables
    tables: list[dict] = []
    for pm in pages:
        for ti, b in enumerate(x for x in pm.blocks if x["type"] == "table"):
            tables.append({"page": pm.page_number, "table_index": ti, "bbox": b["bbox"], "header": b["header"],
                           "rows": b["rows"], "kind": b.get("kind", "grid")})
    item_tables = [t for t in tables if is_item_table(t)]
    max_rows = max((len(t["rows"]) for t in tables), default=0)
    doc_type, title = classify(pages, len(item_tables), max_rows)

    def add_field(group, name, value, numeric, line: Line | None, method=None, conf=None):
        fields.append(Field(group, name, value, numeric, line.page if line else None, line.bbox if line else None,
                            line.text if line else None, method or (line.method if line else "derived"),
                            conf if conf is not None else (line.conf if line else None)))

    if title:
        tl = next((l for l in lines if l.text == title), None)
        add_field("document", "title", title, None, tl)
    add_field("document", "document_type", doc_type, None, None, method="derived", conf=None)

    # ---- parties by section label + name/gstin labels
    by_role: dict[str, Party] = {}
    for l in lines:
        sec_role = None
        if l.section:
            for role, rx in SECTION_ROLES:
                if rx.search(l.section):
                    sec_role = role
                    break
        if doc_type == "gst_registration" and sec_role is None and NAME_LABEL.match(l.text):
            sec_role = "gst_registrant"
        if sec_role and l.text != l.section:
            p = by_role.get(sec_role)
            if p is None:
                p = Party(sec_role, None, None, l.page, None, None, l.method, l.conf)
                by_role[sec_role] = p
            if p.page != l.page:
                continue  # repeated panels on continuation pages: keep first occurrence
            m = NAME_LABEL.match(l.text)
            g = GSTIN_LABEL.search(l.text)
            if m and p.name is None:
                p.name, p.bbox, p.anchor, p.confidence = m.group(3).strip(), l.bbox, l.text, l.conf
            elif g and p.gstin is None:
                p.gstin = g.group(2).strip().rstrip(".,;")
                add_field("party", f"{sec_role}_gstin", p.gstin, None, l)
            elif (p.name is None and l.in_columns and ":" not in l.text and not _is_label(l.text)
                  and not any(ch.isdigit() for ch in l.text[:3]) and len(l.text) < 80):
                # Unlabelled first line under a section heading (e.g. "SUPPLIER" / "Quartz Paper Co.")
                p.name, p.bbox, p.anchor, p.confidence = l.text.strip(), l.bbox, l.text, l.conf
        for role, rx in KV_ROLE:
            m = rx.match(l.text)
            if m and role not in by_role:
                by_role[role] = Party(role, m.group(2).strip(), None, l.page, l.bbox, l.text, l.method, l.conf)
        t = TRADE_LABEL.match(l.text)
        if t and "trade_name" not in {f.name for f in fields}:
            add_field("party", "trade_name", t.group(1).strip(), None, l)
    for role, p in by_role.items():
        if p.name or p.gstin:
            parties.append(p)
            if p.name:
                add_field("party", role, p.name, None, Line(p.anchor or "", p.page, p.bbox, p.confidence, p.method, False, None))
            if p.gstin and not GSTIN_STRICT.match(p.gstin):
                warnings.append(Warn("gstin_format", "info",
                                     f"{role.replace('_', ' ').title()} GSTIN '{p.gstin}' is not in the standard 15-character format; shown as printed.",
                                     p.page, p.bbox, p.gstin))

    # ---- invoice-level fields
    def first_match(rx, group_idx, predicate=None):
        for l in lines:
            m = rx.search(l.text)
            if m and (predicate is None or predicate(m, l)):
                return m.group(group_idx).strip().rstrip(".,;"), l
        return None, None

    is_invoice_like = doc_type in ("invoice", "credit_note", "debit_note")
    if is_invoice_like:
        val, l = first_match(INVNO_LABEL, 2, lambda m, l: any(ch.isdigit() for ch in m.group(2)))
        if val is None:
            for ln in lines[:12]:
                m = INVNO_TITLE.match(ln.text)
                if m and any(ch.isdigit() for ch in m.group(1)):
                    val, l = m.group(1), ln
                    break
        if val is None:
            # subtitle like "NST-441 | 02 DEC 2026 | INR": an ID token next to a date
            for ln in lines[:8]:
                parts = [p.strip() for p in ln.text.split("|")]
                if len(parts) >= 2 and find_date(ln.text) and re.match(r"^[A-Z]{1,6}-?\d[\w\-/]*$", parts[0]):
                    val, l = parts[0], ln
                    break
        name = "credit_note_number" if doc_type == "credit_note" else "invoice_number"
        add_field("invoice", name, val, None, l)
        if val is None:
            warnings.append(Warn("missing_field", "review", "No invoice/document number was found."))

        orig, l = first_match(ORIG_LABEL, 1)
        if orig:
            add_field("invoice", "original_invoice_reference" if doc_type == "credit_note" else "po_or_original_reference", orig, None, l)
        else:
            po, l = first_match(PO_LABEL, 1)
            if po:
                add_field("invoice", "purchase_order_reference", po, None, l)

        date_val, date_line = None, None
        for ln in lines:
            m = DATE_LABEL.search(ln.text)
            if m:
                d = find_date(ln.text[m.end():]) or None
                if d:
                    date_val, date_line = d, ln
                    break
        if date_val is None:
            for ln in [x for x in lines if x.page == 1][:15]:
                d = find_date(ln.text)
                if d:
                    date_val, date_line = d, ln
                    break
        add_field("invoice", "invoice_date", date_val[0] if date_val else None, None, date_line)
        if date_val is None:
            warnings.append(Warn("missing_field", "review", "No invoice date was found."))

        cur, cl = first_match(CURRENCY_LABEL, 1)
        if cur is None:
            for ln in lines[:20] + lines:
                for code, rx in CURRENCY_HINTS:
                    if rx.search(ln.text):
                        cur, cl = code, ln
                        break
                if cur:
                    break
            if cur is None:
                for t in item_tables:
                    for h in t["header"]:
                        for code, rx in CURRENCY_HINTS:
                            if h and rx.search(h):
                                cur = code
                                break
        add_field("invoice", "currency", cur.upper() if cur else None, None, cl)
        if cur is None:
            warnings.append(Warn("missing_field", "review", "Currency is not stated on the document."))
        seller = by_role.get("seller")
        add_field("invoice", "vendor", seller.name if seller else None, None,
                  Line(seller.anchor or "", seller.page, seller.bbox, seller.confidence, seller.method, False, None) if seller else None)
        if not seller or not seller.name:
            warnings.append(Warn("missing_field", "review", "Vendor/supplier name was not found."))

    # ---- totals (from key/value lines and free text)
    totals: dict[str, list[tuple[float, Line, str]]] = {}
    for l in lines:
        for name, rx in TOTAL_LABELS:
            m = rx.search(l.text)
            if not m:
                continue
            v, raw = _first_number_after(l.text, m.end())
            if v is not None:
                totals.setdefault(name, []).append((v, l, raw))
            break
    if is_invoice_like:
        for name in ("subtotal", "total"):
            if totals.get(name):
                v, l, _ = totals[name][-1]
                add_field("totals", "displayed_total" if name == "total" else "displayed_subtotal", fmt(v), v, l)
        for v, l, _ in totals.get("page_subtotal", []):
            add_field("totals", f"page_{l.page}_subtotal", fmt(v), v, l)
        final_page = totals["total"][-1][1].page if totals.get("total") else None
        for kind in ("tax", "charges"):
            for v, l, _ in totals.get(kind, []):
                if final_page is None or l.page == final_page:
                    add_field("totals", kind, fmt(v), v, l)

    # ---- line items
    items: list[Item] = []
    if is_invoice_like and item_tables:
        sig = tuple(sorted(map_header(item_tables[0]["header"]).values()))
        idx = 0
        for t in item_tables:
            colmap = map_header(t["header"])
            if tuple(sorted(colmap.values())) != sig:
                continue
            for r in t["rows"]:
                it = Item(row_index=idx, page=t["page"], bbox=r["bbox"], method=r["method"])
                confs = [c for c in r.get("cell_conf", []) if c is not None]
                it.confidence = min(confs) if confs else None
                for j, h in enumerate(t["header"]):
                    it.raw_cells[h] = r["cells"][j]
                for j, role in colmap.items():
                    cell = r["cells"][j]
                    cbox = r["cell_boxes"][j]
                    if role == "quantity":
                        q, u, ok = parse_qty(cell)
                        it.quantity, it.uom = q, u
                        if not ok:
                            warnings.append(Warn("ambiguous_value", "review",
                                                 f"Row {idx + 1}: quantity '{cell}' is not a readable number; left empty.",
                                                 t["page"], cbox, cell, r["cell_conf"][j]))
                    elif role in ("unit_price", "amount"):
                        v = parse_number(cell)
                        setattr(it, role, v)
                        if cell and v is None:
                            warnings.append(Warn("ambiguous_value", "review",
                                                 f"Row {idx + 1}: {role.replace('_', ' ')} '{cell}' is not a readable number; left empty.",
                                                 t["page"], cbox, cell, r["cell_conf"][j]))
                    elif role in ("sku", "description", "hsn", "uom", "tax_rate"):
                        if role == "uom" and it.uom:
                            continue
                        setattr(it, role, cell)
                if it.quantity is not None and it.unit_price is not None and it.amount is not None:
                    if abs(it.quantity * it.unit_price - it.amount) > 0.011 + 1e-6 * abs(it.amount):
                        warnings.append(Warn("row_arithmetic_mismatch", "review",
                                             f"Row {idx + 1}: quantity × unit price = {fmt(it.quantity * it.unit_price)} but the row shows {fmt(it.amount)}.",
                                             t["page"], r["bbox"], " | ".join(c or "" for c in r["cells"]), it.confidence))
                if it.amount is None:
                    warnings.append(Warn("missing_amount", "review", f"Row {idx + 1} has no readable amount.", t["page"], r["bbox"]))
                items.append(it)
                idx += 1

    # ---- reconciliation (report, never correct)
    recon: dict[str, Any] = {"status": "not_applicable", "checks": []}
    if is_invoice_like:
        amounts = [i.amount for i in items if i.amount is not None]
        rows_sum = round(sum(amounts), 2) if amounts else None
        missing = sum(1 for i in items if i.amount is None)
        subtotal = totals["subtotal"][-1][0] if totals.get("subtotal") else None
        total = totals["total"][-1][0] if totals.get("total") else None
        final_page = totals["total"][-1][1].page if totals.get("total") else None
        tax = round(sum(v for v, l, _ in totals.get("tax", []) if final_page is None or l.page == final_page), 2)
        charges = round(sum(v for v, l, _ in totals.get("charges", []) if final_page is None or l.page == final_page), 2)
        checks = []

        def check(name, expected, displayed, line: Line | None, explain):
            ok = abs(expected - displayed) <= 0.011
            checks.append({"check": name, "computed": round(expected, 2), "displayed": displayed, "difference": round(displayed - expected, 2),
                           "ok": ok, "page": line.page if line else None, "bbox": line.bbox if line else None})
            if not ok:
                warnings.append(Warn("total_mismatch", "review",
                                     f"{explain}: displayed {fmt(displayed)} vs computed {fmt(expected)} (difference {fmt(displayed - expected)}). "
                                     "Values are reported as printed; nothing was corrected.",
                                     line.page if line else None, line.bbox if line else None, line.text if line else None))

        if rows_sum is not None and missing == 0:
            for v, l, _ in totals.get("page_subtotal", []):
                page_sum = round(sum(i.amount for i in items if i.page == l.page and i.amount is not None), 2)
                check(f"page_{l.page}_rows_vs_page_subtotal", page_sum, v, l, f"Page {l.page} subtotal vs its rows")
            if subtotal is not None:
                check("rows_vs_subtotal", rows_sum, subtotal, totals["subtotal"][-1][1], "Subtotal vs sum of line items")
            if total is not None:
                base = subtotal if subtotal is not None else rows_sum
                check("computed_vs_displayed_total", base + tax + charges, total, totals["total"][-1][1],
                      "Total vs " + ("subtotal" if subtotal is not None else "sum of line items") +
                      (" + tax" if tax else "") + (" + charges" if charges else ""))
        if missing:
            warnings.append(Warn("reconciliation_incomplete", "review",
                                 f"{missing} line item(s) have no readable amount, so totals cannot be fully reconciled."))
        if total is None:
            warnings.append(Warn("missing_field", "review", "No displayed total was found."))
        recon = {
            "status": "incomplete" if (missing or total is None or not items) else ("mismatch" if any(not c["ok"] for c in checks) else "match"),
            "rows_sum": rows_sum, "row_count": len(items), "rows_missing_amount": missing,
            "displayed_subtotal": subtotal, "tax": tax or None, "charges": charges or None, "displayed_total": total,
            "checks": checks,
        }
        if rows_sum is not None:
            add_field("totals", "computed_rows_sum", fmt(rows_sum), rows_sum, None, method="derived")

    # ---- registers: declared vs extracted row counts
    if doc_type == "register":
        declared = None
        for l in lines:
            m = re.search(r"records?\s+\d+\s+to\s+\d+\s+of\s+(\d+)", l.text, re.I)
            if m:
                declared = int(m.group(1))
        n_rows = sum(len(t["rows"]) for t in tables if t.get("kind") != "key_value")
        add_field("register", "extracted_row_count", str(n_rows), n_rows, None, method="derived")
        if declared is not None:
            add_field("register", "declared_row_count", str(declared), declared, None, method="derived")
            recon = {"status": "match" if declared == n_rows else "mismatch",
                     "checks": [{"check": "declared_vs_extracted_rows", "computed": n_rows, "displayed": declared, "ok": declared == n_rows}]}
            if declared != n_rows:
                warnings.append(Warn("row_count_mismatch", "review",
                                     f"The document declares {declared} records but {n_rows} rows were extracted."))

    # ---- generic table plausibility: non-numeric values in numeric columns
    for t in tables:
        if t.get("kind") == "key_value" or not t["rows"]:
            continue
        ncol = len(t["header"])
        for j in range(ncol):
            vals = [r["cells"][j] for r in t["rows"] if r["cells"][j]]
            if len(vals) < 3:
                continue
            numeric = [v for v in vals if is_numeric_cell(v)]
            if len(numeric) / len(vals) < 0.7:
                continue
            for r in t["rows"]:
                v = r["cells"][j]
                if v and not is_numeric_cell(v) and not (t in item_tables and is_invoice_like):
                    warnings.append(Warn("ambiguous_value", "review",
                                         f"Column '{t['header'][j]}' holds numbers, but this cell reads '{v}'. Not interpreted; verify against the image.",
                                         t["page"], r["cell_boxes"][j], v, r["cell_conf"][j]))

    # ---- handwriting (post-layout, so notes and handwritten tables are reported once)
    for pm in pages:
        for b in pm.blocks:
            if b["type"] == "table":
                hw_rows = [r for r in b["rows"] if r.get("handwritten")]
                if hw_rows:
                    warnings.append(Warn("handwritten_table", "info",
                                         f"Table on page {pm.page_number} contains {len(hw_rows)} handwritten row(s); text shown is the OCR reading.",
                                         pm.page_number, b["bbox"]))
                    for r in hw_rows:
                        for c, cf, cb in zip(r["cells"], r["cell_conf"], r["cell_boxes"]):
                            if c and cf is not None and cf < 0.9:
                                warnings.append(Warn("ambiguous_handwriting", "review",
                                                     f"Handwritten value read as '{c}' with confidence {cf:.2f}; verify.",
                                                     pm.page_number, cb, c, cf))
            else:
                cand = []
                if b["type"] == "paragraph":
                    cand = b["lines"]
                elif b["type"] == "columns":
                    cand = [l for col in b["columns"] for l in col["lines"]]
                for l in cand:
                    if l.get("handwritten"):
                        sev = "review"
                        conf = l.get("conf")
                        warnings.append(Warn("handwritten_note", sev,
                                             f"Handwritten note: “{l['text']}” (OCR confidence {conf:.2f}). Shown as read; not used to change any value.",
                                             pm.page_number, l["bbox"], l["text"], conf))

    # page-level OCR warnings
    for pm in pages:
        for w in pm.warnings:
            warnings.append(Warn(w.code, w.severity, w.message, pm.page_number, pm.norm(w.bbox) if w.bbox else None, w.anchor_text, w.confidence))

    return Structured(doc_type, title, fields, parties, items, tables, warnings, recon)

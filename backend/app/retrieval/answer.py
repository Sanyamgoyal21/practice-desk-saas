"""Grounded answer generation over one client workspace.

Two evidence paths, both of which only ever read READY documents of the selected client:

* Party / role questions ("who supplied …", "who manufactured …", "GSTIN of the manufacturer …",
  "bill-to party …") are answered from the structured DocumentParty rows produced at extraction
  time, so seller, bill-to, ship-to, manufacturer and GST registrant are never blended together.
  Documents are matched by the item / subject words of the question (line-item descriptions,
  title, party names), and a manufacturer's GSTIN is looked up only through a GST registration
  record whose registrant name matches.
* Everything else goes through hybrid retrieval (BM25 + dense + cross-encoder) and sentence-level
  extraction: the evidence sentences are scored against the question by the cross-encoder, the
  best ones are quoted with citations, and competing values (e.g. two different deadlines) are
  listed side by side together with any precedence / override language — never silently merged.

When the evidence is too weak the answer is exactly "Not found in the indexed documents." The
answer text is built only from quoted document text and extracted fields; nothing is invented.
An optional LLM (see llm.py) may rephrase the answer from the same numbered evidence; its
citations are validated and it falls back to this extractive answer on any problem.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DocStatus, Document, DocumentChunk, DocumentParty, ExtractedLineItem, ExtractionWarning
from .search import STOP, Hit, get_reranker, load_workspace_index, search, stem, tokenize

NOT_FOUND = "Not found in the indexed documents."
ANSWER_VERSION = "a13"  # part of the cache key: bump whenever answer logic changes

# Cross-encoder (ms-marco MiniLM) logit thresholds, calibrated on the evaluation questions
# (see EVALUATION/evaluation_report.md). Lexical fallback scores live on a different scale.
CE_ANSWER_MIN = 0.0       # best sentence must reach this to count as an answer
QUESTION_FILLER = {stem(w) for w in """happen happens happened many much have has had need needs get gets say says said mean means
exist exists occur occurs handle handled go goes kind type sort exactly actually currently mention mentioned""".split()}
CE_STRONG = 3.0          # a match this strong is trusted even if some question words are absent
CE_RELATED_MARGIN = 3.0   # other sentences within this margin of the best are quoted too
LEX_ANSWER_MIN = 0.0

ROLE_PATTERNS = {
    "manufacturer": re.compile(r"\b(manufactur\w*|made\s+by|maker|produced\s+by|producer)\b", re.I),
    "seller": re.compile(r"\b(supplier|supplied|supplies|supply|seller|sold|vendor|issued\s+by|billed\s+from|bill\s+from)\b", re.I),
    "bill_to": re.compile(r"\b(bill(?:ed)?[\s-]+to|buyer|bought|purchaser|customer|invoiced\s+to)\b", re.I),
    "ship_to": re.compile(r"\b(ship(?:ped)?[\s-]+to|consignee|deliver(?:ed|y)?\s+to)\b", re.I),
    "gst_registrant": re.compile(r"\b(registrant|gst\s+registration|registered\s+(?:person|taxpayer|entity))\b", re.I),
}
GSTIN_Q = re.compile(r"\b(gstin|gst\s*(?:no|number|id|registration\s+number)|tax\s+id)\b", re.I)
WHO_Q = re.compile(r"^\s*(who|which\s+(?:company|entity|party|firm|business|vendor|supplier)|name\s+the|what\s+(?:company|entity))\b", re.I)
ROLE_LABEL = {"seller": "Seller / supplier", "bill_to": "Bill-to party", "ship_to": "Ship-to party",
              "manufacturer": "Manufacturer", "gst_registrant": "GST registrant"}
ROLE_WORDS = set("""who whom which company entity party firm business name named gstin gst number registration registered
supplier supplied supply supplies seller sold vendor manufacturer manufactured manufacture made maker produced producer
bill billed ship shipped buyer bought purchaser customer consignee delivered delivery invoice invoiced issued from to
registrant taxpayer id tax what is the of for a an and was were by""".split())

DURATION_RE = re.compile(
    r"\b(\d{1,3}|one|two|three|five|seven|ten|fourteen|fifteen|twenty|thirty|forty[- ]five|sixty|ninety)\s*(?:\(\d{1,3}\)\s*)?"
    r"[-\s]?(calendar|business|working|banking)?[-\s]?(day|week|month|hour|year)s?\b", re.I)
WORDNUM = {"one": 1, "two": 2, "three": 3, "five": 5, "seven": 7, "ten": 10, "fourteen": 14, "fifteen": 15, "twenty": 20,
           "thirty": 30, "forty-five": 45, "forty five": 45, "sixty": 60, "ninety": 90}
AMOUNT_RE = re.compile(r"(?:₹|INR|Rs\.?|USD|\$)\s?\d[\d,]*(?:\.\d+)?|\b\d{1,3}(?:,\d{2,3})+(?:\.\d+)?\b|\b\d+\.\d{2}\b")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+\d{4}\b", re.I)
DURATION_Q = re.compile(r"\b(deadline|due|within|how\s+(?:long|many\s+days)|time\s*limit|period|days?|weeks?|months?|by\s+when|window|notice)\b", re.I)
AMOUNT_Q = re.compile(r"\b(total|amount|how\s+much|value|price|cost|sum|balance|payable|tax)\b", re.I)
DATE_Q = re.compile(r"\b(date|when|dated)\b", re.I)
OVERRIDE_RE = re.compile(r"\b(overrid\w*|supersed\w*|prevail\w*|notwithstanding|takes?\s+precedence|precedence|in\s+place\s+of|"
                         r"instead\s+of|replac\w*|applies?\s+only|only\s+appl\w*|except\w*)\b", re.I)
AMEND_RE = re.compile(r"\b(amend\w*|chang\w*|modif\w*|supersed\w*|replac\w*|revis\w*|overrid\w*)\b", re.I)
NEG_STATEMENT_RE = re.compile(r"\b(?:does|do|did|is|are|was|were)\s+not\s+(?:\w+\s+){0,3}?(?:change|state|specify|set\s+out|mention|alter|"
                              r"modify|amend|extend)\w*|\bnot\s+(?:stated|specified|mentioned)\b", re.I)


@dataclass
class Evidence:
    document_id: str
    filename: str
    page: int
    bbox: list | None
    quote: str
    section_path: str = ""
    context_text: str = ""
    score: float | None = None
    chunk_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class Answer:
    text: str
    status: str  # answered | not_found | conflict | partial
    evidence: list[Evidence] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        return {"text": self.text, "status": self.status, "evidence": [e.to_dict() for e in self.evidence], "meta": self.meta}

    @staticmethod
    def from_payload(p: dict[str, Any]) -> "Answer":
        return Answer(p["text"], p["status"], [Evidence(**e) for e in p.get("evidence", [])], dict(p.get("meta", {})))


# ------------------------------------------------------------------ helpers
def _norm_name(s: str | None) -> str:
    s = (s or "").lower()
    s = re.sub(r"\b(pvt|private|ltd|limited|llp|inc|co|company|the)\b\.?", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _content_tokens(text: str) -> list[str]:
    return [t for t in tokenize(text) if t not in {stem(w) for w in ROLE_WORDS} and len(t) > 1]


def _short(s: str, n: int = 320) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def _duration_values(s: str) -> list[str]:
    out = []
    for m in DURATION_RE.finditer(s):
        n = m.group(1).lower()
        n = str(WORDNUM.get(n, n))
        kind = (m.group(2) or "").lower()
        unit = m.group(3).lower()
        out.append(f"{n} {kind + ' ' if kind else ''}{unit}{'s' if n != '1' else ''}")
    return out


def _values(question: str, s: str) -> list[str]:
    if DURATION_Q.search(question):
        return _duration_values(s)
    if AMOUNT_Q.search(question):
        return [re.sub(r"\s+", "", m.group(0)) for m in AMOUNT_RE.finditer(s)]
    if DATE_Q.search(question):
        return [m.group(0) for m in DATE_RE.finditer(s)]
    return []


HEADING_LINE = re.compile(r"^(\d+(\.\d+)*\.?\s+\S.{0,70}|[A-Z0-9][A-Z0-9 &/,\-]{2,60})$")


def _split_para(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.;!?])\s+(?=[A-Z(\"'“])", text) if len(x.strip()) > 3]


def _sentences(chunk_text: str) -> list[str]:
    """Split chunk text into answer units. Wrapped PDF lines are re-joined into paragraphs first;
    table rows keep their header ("Header: value; ...") so a row is meaningful on its own."""
    lines = [l.strip() for l in chunk_text.split("\n") if l.strip()]
    out: list[str] = []
    header = None
    para: list[str] = []

    def flush():
        if para:
            out.extend(_split_para(" ".join(para)))
            para.clear()

    for l in lines:
        if l.startswith("|") or l.count(" | ") >= 2:
            flush()
            cells = [c.strip() for c in l.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            if header is None:
                header = cells
                continue
            out.append("; ".join(f"{h}: {c}" for h, c in zip(header, cells) if c) if header else " | ".join(cells))
            continue
        header = None
        l = l.lstrip("#✎ ").strip()
        if not l:
            continue
        if re.match(r"^[A-Za-z][\w /.&()\-]{1,40}:\s*\S", l) and not re.search(r"[a-z]{3,}\s[a-z]{3,}\s[a-z]{3,}\s[a-z]{3,}", l[:40]):
            flush()
            out.append(l)
            continue
        if HEADING_LINE.match(l) and not re.search(r"[.;:,]$", l) and not para:
            out.append(l) if len(l) > 3 else None
            continue
        para.append(l)
        if re.search(r"[.!?:]$", l) and len(l) < 60:  # short line ending a sentence → paragraph break
            flush()
    flush()
    return out


def _evidence_from_hit(h: Hit, quote: str, score: float | None) -> Evidence:
    c = h.chunk
    bbox, page = c.bbox, c.page
    # Narrow the highlight to the line(s) the quote came from, when they can be located.
    qn = re.sub(r"\W+", "", quote.lower())[:60]
    for ref in c.line_refs:
        t = re.sub(r"\W+", "", (ref.get("text") or "").lower())
        if t and qn and (qn[:30] in t or t[:30] in qn):
            bbox, page = ref.get("bbox") or bbox, ref.get("page") or page
            break
    return Evidence(c.document_id, c.filename, page, bbox, quote, c.section_path, _short(c.context_text or c.text, 1200), score, c.id)


# ------------------------------------------------------------------ role questions
def detect_roles(question: str) -> list[str]:
    roles = [r for r, rx in ROLE_PATTERNS.items() if rx.search(question)]
    if not roles and GSTIN_Q.search(question) and WHO_Q.search(question):
        roles = ["seller"]
    return roles


def _doc_profiles(db: Session, firm_id: str, client_id: str, document_ids: list[str] | None):
    q = select(Document).where(Document.firm_id == firm_id, Document.client_id == client_id, Document.status == DocStatus.ready.value)
    if document_ids:
        q = q.where(Document.id.in_(document_ids))
    docs = {d.id: d for d in db.scalars(q)}
    if not docs:
        return docs, {}, {}
    parties: dict[str, list[DocumentParty]] = defaultdict(list)
    for p in db.scalars(select(DocumentParty).where(DocumentParty.document_id.in_(list(docs)))):
        parties[p.document_id].append(p)
    items: dict[str, list[ExtractedLineItem]] = defaultdict(list)
    for it in db.scalars(select(ExtractedLineItem).where(ExtractedLineItem.document_id.in_(list(docs)))):
        items[it.document_id].append(it)
    return docs, parties, items


def _party_evidence(doc: Document, p: DocumentParty) -> Evidence:
    quote = p.anchor_text or f"{p.name or ''} {p.gstin or ''}".strip()
    return Evidence(doc.id, doc.filename, p.page_number or 1, p.bbox, _short(quote), f"{ROLE_LABEL.get(p.role, p.role)} block",
                    _short(f"{ROLE_LABEL.get(p.role, p.role)}: {p.name or 'name not extracted'}"
                           + (f" · GSTIN {p.gstin}" if p.gstin else " · no GSTIN printed"), 600), None, None)


def answer_role_question(db: Session, firm_id: str, client_id: str, question: str, roles: list[str],
                         document_ids: list[str] | None) -> Answer | None:
    docs, parties, items = _doc_profiles(db, firm_id, client_id, document_ids)
    if not docs:
        return None
    subject = set(_content_tokens(question))
    want_gstin = bool(GSTIN_Q.search(question))

    # Match documents by the subject words of the question.
    scored = []
    for did, d in docs.items():
        if d.doc_type == "gst_registration":
            continue  # registrations are used for GSTIN lookup, not as the transaction itself
        its = items.get(did, [])
        head_tokens = set(tokenize(d.filename + " " + " ".join((p.name or "") for p in parties.get(did, []))))
        if not subject:
            s = 1.0 if parties.get(did) else 0.0
        else:
            # share of line items whose description mentions the subject, and whether the title/parties do
            item_tok = [set(tokenize((it.description or "") + " " + (it.sku or ""))) for it in its]
            item_share = (sum(1 for t in item_tok if subject & t) / len(its)) if its else 0.0
            if any(subject <= t for t in item_tok):  # one line item names exactly what was asked about
                item_share = max(item_share, 0.5)
            head = len(subject & head_tokens) / len(subject)
            s = 0.6 * item_share + 0.4 * head if its else 0.9 * head
        if s > 0:
            scored.append((s, did))
    if not scored:
        return None
    scored.sort(reverse=True)
    best = scored[0][0]
    if subject and best < 0.3:
        return None  # subject not recognised in any document's items or parties → let retrieval decide
    matched = [did for s, did in scored if s >= max(0.5 * best, 0.2)][:6]

    # GST registration records, for manufacturer/other GSTIN lookup by registrant name.
    registrants: dict[str, tuple[Document, DocumentParty]] = {}
    for did, d in docs.items():
        for p in parties.get(did, []):
            if p.role == "gst_registrant" and p.name:
                registrants.setdefault(_norm_name(p.name), (d, p))

    evidence: list[Evidence] = []

    def cite(ev: Evidence) -> int:
        for i, e in enumerate(evidence):
            if e.document_id == ev.document_id and e.page == ev.page and e.quote == ev.quote:
                return i + 1
        evidence.append(ev)
        return len(evidence)

    lines: list[str] = []
    any_found = False
    missing_roles = []
    for did in matched:
        d = docs[did]
        dparties = parties.get(did, [])
        head = f"**{d.filename}**"
        inv = next((p for p in dparties if p.role == "seller"), None)
        sub: list[str] = []
        for role in roles:
            ps = [p for p in dparties if p.role == role]
            if not ps:
                sub.append(f"- {ROLE_LABEL[role]}: not stated in this document.")
                missing_roles.append(role)
                continue
            for p in ps:
                any_found = True
                n = cite(_party_evidence(d, p))
                g = ""
                same_seller = next((q for q in dparties if q.role == "seller" and q.gstin and q is not p
                                    and _norm_name(q.name) == _norm_name(p.name)), None)
                if want_gstin or role in ("seller", "gst_registrant"):
                    if p.gstin:
                        g = f", GSTIN {p.gstin}"
                    elif same_seller is not None:
                        m = cite(_party_evidence(d, same_seller))
                        g = (f"; the same entity is named as seller on this document, with GSTIN {same_seller.gstin} [{m}]")
                    else:
                        reg = registrants.get(_norm_name(p.name))
                        if reg:
                            rd, rp = reg
                            m = cite(_party_evidence(rd, rp))
                            g = (f"; this document prints no GSTIN for the {ROLE_LABEL[role].lower()}, but the GST registration "
                                 f"record **{rd.filename}** lists {rp.name} with GSTIN {rp.gstin or 'not printed'} [{m}]")
                            notes = db.scalars(select(ExtractionWarning).where(
                                ExtractionWarning.document_id == rd.id, ExtractionWarning.code == "handwritten_note")).all()
                            for w in notes[:2]:
                                g += f" (handwritten note on that record: “{_short(w.anchor_text or w.message, 120)}”)"
                        elif want_gstin:
                            g = "; no GSTIN is printed for this party and no matching GST registration record was found"
                if g.startswith(", GSTIN"):
                    sub.append(f"- {ROLE_LABEL[role]}: {p.name or 'name not extracted'}{g} [{n}].")
                else:
                    sub.append(f"- {ROLE_LABEL[role]}: {p.name or 'name not extracted'} [{n}]{g}.")
        # Keep roles separate: say explicitly when seller and manufacturer differ.
        man = next((p for p in dparties if p.role == "manufacturer"), None)
        if inv and man and ("manufacturer" in roles or "seller" in roles):
            if _norm_name(inv.name) != _norm_name(man.name):
                other = "manufacturer" if "seller" in roles and "manufacturer" not in roles else "seller"
                o = man if other == "manufacturer" else inv
                if other not in roles:
                    n = cite(_party_evidence(d, o))
                    sub.append(f"- Note: the {ROLE_LABEL[other].lower()} on this document is a different entity — {o.name} [{n}].")
            elif "manufacturer" in roles and "seller" not in roles:
                sub.append("- The seller is also stated as the manufacturer.")
        lines.append(head + "\n" + "\n".join(sub))

    if not any_found:
        text = (NOT_FOUND + " The matching document(s) do not state the requested party: "
                + ", ".join(f"**{docs[d].filename}**" for d in matched) + ".")
        return Answer(text, "not_found", evidence, {"path": "roles", "roles": roles, "matched_documents": matched})
    intro = "From the extracted party blocks (seller, bill-to, manufacturer and registrant are kept separate):"
    if len(matched) > 1:
        intro += f" {len(matched)} documents match the question."
    status = "partial" if missing_roles else "answered"
    return Answer(intro + "\n\n" + "\n\n".join(lines), status, evidence,
                  {"path": "roles", "roles": roles, "matched_documents": matched})


# ------------------------------------------------------------------ invoice field questions
FIELD_INTENTS: list[tuple[str, re.Pattern, list[str]]] = [
    ("row_count", re.compile(r"\bhow\s+many\s+(rows?|invoices?|entries|line\s+items?|items?|records?|lines?)\b", re.I), []),
    ("original_reference", re.compile(r"\b(original\s+invoice|which\s+invoice|refer(?:s|ence|enced)?\b|against\s+which)", re.I),
     ["original_invoice_reference", "po_or_original_reference"]),
    ("purchase_order", re.compile(r"\b(purchase\s+order|p\.?o\.?\s*(?:no|number|ref)?)\b", re.I),
     ["purchase_order_reference", "po_or_original_reference"]),
    ("invoice_number", re.compile(r"\b(invoice|bill|document|credit\s+note|debit\s+note)\s*(no\.?|number|#)", re.I),
     ["invoice_number", "credit_note_number"]),
    ("invoice_date", re.compile(r"\b(invoice|bill|document|credit\s+note|issue)\s+date\b|\bdate\s+of\s+(the\s+)?(invoice|bill|issue|credit\s+note)|"
                                r"\bwhen\s+was\b.*\b(invoice|bill|issued|credit\s+note)\b|\bdated\b|\bdate\b.*\b(invoice|bill|credit\s+note)\b", re.I),
     ["invoice_date"]),
    ("currency", re.compile(r"\bcurrenc", re.I), ["currency"]),
    ("charges", re.compile(r"\b(freight|handling|shipping|packing|delivery\s+charges?|charges?)\b", re.I), ["charges"]),
    ("subtotal", re.compile(r"\b(sub[\s-]?total|taxable\s+(value|amount))\b", re.I), ["displayed_subtotal"]),
    ("tax", re.compile(r"\b(tax\s+amount|total\s+tax|gst\s+amount|igst|cgst|sgst|how\s+much\s+(gst|tax))\b", re.I), ["tax"]),
    ("total", re.compile(r"\b(total|grand\s+total|amount\s+payable|invoice\s+(value|amount)|how\s+much|amount\s+due|net\s+amount)\b", re.I),
     ["displayed_total"]),
]
FIELD_WORDS = set("""total grand amount payable value due net how much many rows row invoices invoice entries entry line lines items item
records record original reference referenced refers which against purchase order po number no date dated issue issued when currency
freight handling shipping packing delivery charge charges subtotal sub taxable tax gst igst cgst sgst bill document credit debit note
the of on in for what is was""".split())
TRANSACTION_TYPES = {"invoice", "credit_note", "debit_note", "register"}
DOC_TYPE_Q = [("credit_note", re.compile(r"\bcredit\s+note", re.I)), ("debit_note", re.compile(r"\bdebit\s+note", re.I)),
              ("register", re.compile(r"\bregister\b", re.I))]
ID_TOKEN = re.compile(r"\b[A-Z]{1,6}-?[A-Z0-9]*\d[A-Z0-9\-/]*\b")


def detect_field_intent(question: str):
    for name, rx, fields in FIELD_INTENTS:
        if rx.search(question):
            return name, fields
    return None


def _field_evidence(doc: Document, f) -> Evidence:
    label = f.name.replace("_", " ")
    quote = f.anchor_text or f"{label}: {f.value}"
    return Evidence(doc.id, doc.filename, f.page_number or 1, f.bbox, _short(quote), label,
                    _short(f"{label}: {f.value if f.value is not None else 'not stated'}", 400), None, None)


RECENCY_NOUN = r"(?:invoices?|bills?|credit\s+notes?|debit\s+notes?|documents?|uploads?|files?|ones?)"
NEWEST_Q = re.compile(r"\b(?:most\s+recent(?:ly)?|latest|newest|last|recent)\s+(?:uploaded\s+)?" + RECENCY_NOUN + r"\b|"
                      r"\b(?:most\s+recently|last)\s+uploaded\b", re.I)
OLDEST_Q = re.compile(r"\b(?:oldest|earliest|first)\s+(?:uploaded\s+)?" + RECENCY_NOUN + r"\b|\bfirst\s+uploaded\b", re.I)
BY_UPLOAD_Q = re.compile(r"\buploa\w*", re.I)
SELECTOR_WORDS = set("""most recent recently latest newest last oldest earliest first upload uploaded uploads file files one ones
summarise summarize summary summarised summarized overview outline key details detail points facts tell me about describe brief
briefly give provide please quick short""".split())


def _iso_date(v: Any) -> str | None:
    m = re.match(r"^\s*(\d{4}-\d{2}-\d{2})", str(v or ""))
    return m.group(1) if m else None


def _select_transaction_docs(db: Session, firm_id: str, client_id: str, question: str, document_ids: list[str] | None):
    """Pick the invoice-like documents a question is about: by printed id, by "most recent / oldest", or by subject words.
    Returns (docs, fields, items, matched ids, note on how they were chosen) or None when nothing fits."""
    from ..models import ExtractedField

    docs, parties, items = _doc_profiles(db, firm_id, client_id, document_ids)
    docs = {k: d for k, d in docs.items() if d.doc_type in TRANSACTION_TYPES}
    for dtype, rx in DOC_TYPE_Q:
        if rx.search(question) and any(d.doc_type == dtype for d in docs.values()):
            docs = {k: d for k, d in docs.items() if d.doc_type == dtype}
            break
    if not docs:
        return None
    fields: dict[str, dict[str, Any]] = defaultdict(dict)
    for f in db.scalars(select(ExtractedField).where(ExtractedField.document_id.in_(list(docs)))):
        fields[f.document_id][f.name] = f
    q_ids = {t.upper() for t in ID_TOKEN.findall(question)}
    ignore = {stem(w) for w in FIELD_WORDS | SELECTOR_WORDS}
    subject = {t for t in tokenize(question) if t not in ignore and t not in STOP and len(t) > 1}

    newest, oldest = bool(NEWEST_Q.search(question)), bool(OLDEST_Q.search(question))
    if (newest or oldest) and not q_ids and not subject:
        # Order by the printed invoice date; documents without one, and ties, fall back to upload time.
        by_upload = bool(BY_UPLOAD_Q.search(question))
        def key(did: str):
            d = docs[did]
            printed = None if by_upload else _iso_date(fields[did].get("invoice_date").value if "invoice_date" in fields[did] else None)
            return (printed or d.created_at.date().isoformat(), d.created_at)
        order = sorted(docs, key=key, reverse=newest)
        pick = order[0]
        printed = _iso_date(fields[pick]["invoice_date"].value) if "invoice_date" in fields[pick] else None
        word = "Most recent" if newest else "Oldest"
        if by_upload or not printed:
            note = f"{word} by upload time: **{docs[pick].filename}**."
        else:
            same = sum(1 for did in docs if key(did)[0] == printed)
            note = f"{word} by printed invoice date ({printed}): **{docs[pick].filename}**." + (
                f" {same} documents share that date, so the {'latest' if newest else 'earliest'} upload among them was used." if same > 1 else "")
        return docs, fields, items, [pick], note

    scored = []
    for did, d in docs.items():
        fs = fields.get(did, {})
        ids = {str(fs[k].value).upper() for k in ("invoice_number", "credit_note_number", "original_invoice_reference")
               if k in fs and fs[k].value}
        if q_ids and q_ids & ids:
            scored.append((2.0, did))
            continue
        its = items.get(did, [])
        head = set(tokenize(" ".join([d.filename, d.doc_type or "", *(p.name or "" for p in parties.get(did, [])), *ids])))
        if not subject:
            sc = 0.5
        else:
            item_tok = [set(tokenize(it.description or "")) for it in its]
            share = (sum(1 for t in item_tok if subject & t) / len(its)) if its else 0.0
            if any(subject <= t for t in item_tok):
                share = max(share, 0.5)
            sc = 0.6 * share + 0.4 * len(subject & head) / len(subject) if its else 0.9 * len(subject & head) / len(subject)
        if sc > 0:
            scored.append((sc, did))
    if not scored:
        return None
    scored.sort(key=lambda x: -x[0])
    best = scored[0][0]
    if best < 0.3 or (not subject and not q_ids and len(scored) > 6):
        return None
    matched = [did for sc, did in scored if sc >= max(0.5 * best, 0.3)][:6]
    return docs, fields, items, matched, ""


def answer_field_question(db: Session, firm_id: str, client_id: str, question: str, intent: tuple,
                          document_ids: list[str] | None) -> Answer | None:
    from ..models import ExtractedField

    name, field_names = intent
    sel = _select_transaction_docs(db, firm_id, client_id, question, document_ids)
    if sel is None:
        return None
    docs, fields, items, matched, chosen_note = sel

    evidence: list[Evidence] = []

    def cite(ev: Evidence) -> int:
        for i, e in enumerate(evidence):
            if e.document_id == ev.document_id and e.page == ev.page and e.quote == ev.quote:
                return i + 1
        evidence.append(ev)
        return len(evidence)

    blocks, found_any = [], False
    for did in matched:
        d, fs = docs[did], fields.get(did, {})
        lines = []
        if name == "row_count":
            dec, ext = fs.get("declared_row_count"), fs.get("extracted_row_count")
            n_items = len(items.get(did, []))
            if dec is not None and dec.value is not None:
                found_any = True
                lines.append(f"- Row count stated in the document: {dec.value} [{cite(_field_evidence(d, dec))}]")
            if ext is not None and ext.value is not None:
                found_any = True
                lines.append(f"- Rows extracted from the tables: {ext.value}"
                             + (" (matches the stated count)" if dec is not None and str(dec.value) == str(ext.value) else ""))
            elif n_items:
                found_any = True
                first = min(items[did], key=lambda it: it.row_index)
                ev = Evidence(d.id, d.filename, first.page_number, first.bbox, _short(first.description or "first line item"),
                              "line items", "", None, None)
                lines.append(f"- Line items extracted: {n_items} [{cite(ev)}]")
        elif name == "charges" and "charges" not in fs:
            words = set(tokenize(question)) & {stem(w) for w in ("freight", "handling", "shipping", "packing", "delivery")}
            its = [it for it in items.get(did, []) if words & set(tokenize(it.description or ""))]
            for it in its[:3]:
                found_any = True
                ev = Evidence(d.id, d.filename, it.page_number, it.bbox, _short(f"{it.description} | {it.amount}"),
                              "line item", "", None, None)
                lines.append(f"- {it.description}: {it.amount if it.amount is not None else 'amount not readable'} [{cite(ev)}]")
            if not its:
                lines.append("- No separate charge is stated in this document.")
        else:
            f = next((fs[k] for k in field_names if k in fs and fs[k].value not in (None, "")), None)
            label = field_names[0].replace("displayed_", "").replace("_", " ") if field_names else name
            if f is None:
                lines.append(f"- {label.capitalize()}: not stated (or not readable) in this document — reported as missing, not zero.")
            else:
                found_any = True
                lines.append(f"- {label.capitalize()}: **{f.value}** [{cite(_field_evidence(d, f))}]")
            if name in ("total", "subtotal", "tax", "charges") and d.doc_type != "register":
                rs = fs.get("summary")
                recon = {}
                if rs is not None and rs.value:
                    import json

                    try:
                        recon = json.loads(rs.value)
                    except ValueError:
                        recon = {}
                for chk in recon.get("checks", []):
                    if not chk.get("ok"):
                        lines.append(f"- Reconciliation: {chk['check'].replace('_', ' ')} — computed {chk['computed']:,.2f} vs "
                                     f"displayed {chk['displayed']:,.2f} (difference {chk['difference']:,.2f}). "
                                     "Reported as found; nothing was corrected.")
                if recon.get("status") == "match":
                    lines.append("- Reconciliation: line items, subtotal and total agree.")
                elif recon.get("status") == "incomplete":
                    lines.append("- Reconciliation incomplete: some amounts could not be read.")
        blocks.append(f"**{d.filename}**\n" + "\n".join(lines))
    if not found_any:
        return Answer(NOT_FOUND + " The matching document(s) do not state it: " + ", ".join(f"**{docs[d].filename}**" for d in matched)
                      + ".", "not_found", evidence, {"path": "fields", "intent": name, "matched_documents": matched})
    intro = "From the extracted invoice fields:" if len(matched) == 1 else f"From the extracted invoice fields ({len(matched)} documents match):"
    if chosen_note:
        intro = chosen_note + " " + intro
    return Answer(intro + "\n\n" + "\n\n".join(blocks), "answered", evidence,
                  {"path": "fields", "intent": name, "matched_documents": matched})


# ------------------------------------------------------------------ invoice summaries
SUMMARY_Q = re.compile(r"\b(summar\w*|overview|outline|key\s+(?:details|points|facts|information)|tell\s+me\s+about|describe|"
                       r"brief(?:ly)?\s+(?:on|about)|what(?:'s|\s+is)\s+in)\b", re.I)
SUMMARY_FIELDS = [("invoice_number", "Number"), ("credit_note_number", "Credit note number"), ("invoice_date", "Date"),
                  ("currency", "Currency"), ("displayed_subtotal", "Subtotal"), ("tax", "Tax"), ("displayed_total", "Total")]


def answer_summary_question(db: Session, firm_id: str, client_id: str, question: str,
                            document_ids: list[str] | None) -> Answer | None:
    """Summarise invoice-like documents from their extracted, page-referenced fields. Every stated fact is cited;
    nothing is generated beyond what extraction found."""
    import json

    if not SUMMARY_Q.search(question):
        return None
    sel = _select_transaction_docs(db, firm_id, client_id, question, document_ids)
    if sel is None:
        return None
    docs, fields, items, matched, chosen_note = sel
    evidence: list[Evidence] = []

    def cite(ev: Evidence) -> int:
        for i, e in enumerate(evidence):
            if e.document_id == ev.document_id and e.page == ev.page and e.quote == ev.quote:
                return i + 1
        evidence.append(ev)
        return len(evidence)

    parties: dict[str, list[DocumentParty]] = defaultdict(list)
    for pt in db.scalars(select(DocumentParty).where(DocumentParty.document_id.in_(matched))):
        parties[pt.document_id].append(pt)
    warns: dict[str, list[ExtractionWarning]] = defaultdict(list)
    for w in db.scalars(select(ExtractionWarning).where(ExtractionWarning.document_id.in_(matched))):
        warns[w.document_id].append(w)

    blocks = []
    for did in matched:
        d, fs = docs[did], fields.get(did, {})
        kind = (d.doc_type or "document").replace("_", " ")
        lines = []
        for role in ("seller", "bill_to", "ship_to", "manufacturer"):
            pt = next((x for x in parties.get(did, []) if x.role == role and x.name), None)
            if pt is not None:
                lines.append(f"- {ROLE_LABEL.get(role, role).capitalize()}: **{pt.name}**"
                             + (f" (GSTIN {pt.gstin})" if pt.gstin else "") + f" [{cite(_party_evidence(d, pt))}]")
        for key, label in SUMMARY_FIELDS:
            f = fs.get(key)
            if f is not None and f.value not in (None, ""):
                lines.append(f"- {label}: **{f.value}** [{cite(_field_evidence(d, f))}]")
        its = items.get(did, [])
        if its:
            first = min(its, key=lambda it: it.row_index)
            ev = Evidence(d.id, d.filename, first.page_number, first.bbox, _short(first.description or "first line item"),
                          "line items", "", None, None)
            pages = sorted({it.page_number for it in its if it.page_number})
            lines.append(f"- Line items: {len(its)}" + (f" on page(s) {', '.join(map(str, pages))}" if pages else "") + f" [{cite(ev)}]")
        recon = {}
        if fs.get("summary") is not None and fs["summary"].value:
            try:
                recon = json.loads(fs["summary"].value)
            except ValueError:
                recon = {}
        for chk in recon.get("checks", []):
            if not chk.get("ok"):
                lines.append(f"- Reconciliation: {chk['check'].replace('_', ' ')} — computed {chk['computed']:,.2f} vs displayed "
                             f"{chk['displayed']:,.2f} (difference {chk['difference']:,.2f}); reported, not corrected.")
        if recon.get("status") == "match":
            lines.append("- Reconciliation: line items, subtotal and total agree.")
        review = [w for w in warns.get(did, []) if w.severity in ("review", "error")]
        if review:
            codes = sorted({w.code.replace("_", " ") for w in review})
            w0 = review[0]
            ev = Evidence(d.id, d.filename, w0.page_number or 1, w0.bbox, _short(w0.anchor_text or w0.message), "warning", "", None, None)
            lines.append(f"- Needs review: {len(review)} warning(s) ({', '.join(codes)}) [{cite(ev)}]")
        if not lines:
            lines.append("- No fields could be extracted from this document.")
        blocks.append(f"**{d.filename}** ({kind}, {d.page_count or '?'} page{'s' if (d.page_count or 0) != 1 else ''})\n" + "\n".join(lines))
    if not evidence:
        return Answer(NOT_FOUND, "not_found", [], {"path": "summary", "matched_documents": matched})
    intro = (chosen_note + " " if chosen_note else "") + ("Summary from the extracted fields:" if len(matched) == 1
                                                          else f"Summary from the extracted fields ({len(matched)} documents):")
    return Answer(intro + "\n\n" + "\n\n".join(blocks), "answered", evidence, {"path": "summary", "matched_documents": matched})


# ------------------------------------------------------------------ generic extractive QA
CHANGE_Q = re.compile(r"^\s*(does|do|did|is|are|has|have|will|can)\b.*\b(chang|amend|modif|alter|overrid|supersed|affect|"
                      r"state|specif|extend|replac)\w*", re.I)
QUALIFIER_RE = re.compile(r"\b(overrid\w*|supersed\w*|prevail\w*|notwithstanding|precedence|only|unless|does\s+not|"
                          r"do\s+not|is\s+not)\b", re.I)


XREF_RE = re.compile(r"\b(?:section|clause|schedule|paragraph)\s+([0-9]{1,2}(?:\.[0-9]+)*|[A-Z])\b", re.I)


def _resolve_reference(db: Session, firm_id: str, client_id: str, document_id: str, ref: str, question: str, rr):
    """Find the provision a sentence refers to ("overrides … Section 01") in the same document."""
    idx, _ = load_workspace_index(db, firm_id, client_id)
    want = ref.lstrip("0") or "0"
    pool = []
    for c in idx.chunks:
        if c.document_id != document_id or not c.section_path:
            continue
        top = c.section_path.split(">")[0].strip()
        m = re.match(r"^(?:schedule\s+)?([0-9]+(?:\.[0-9]+)*|[A-Z])[.:\s]", top, re.I)
        if m and (m.group(1).lstrip("0") or "0").lower() == want.lower():
            for s in _sentences(c.text):
                pool.append((s, c))
    if not pool:
        return None
    sc = rr.score(question, [f"{c.section_path}. {s}" for s, c in pool])
    best = max(range(len(pool)), key=lambda i: sc[i])
    return pool[best][0], pool[best][1], float(sc[best])


def answer_from_retrieval(db: Session, firm_id: str, client_id: str, question: str,
                          document_ids: list[str] | None, top_k: int = 8) -> tuple[Answer, list[Hit], dict]:
    hits, smeta = search(db, firm_id, client_id, question, document_ids, top_k=top_k)
    if not hits:
        return Answer(NOT_FOUND, "not_found", [], {"path": "retrieval", "reason": "no_candidates"}), hits, smeta

    rr = get_reranker()
    is_ce = rr.name.startswith("cross-encoder")
    t0 = time.time()
    cands: list[tuple[str, Hit]] = []
    seen = set()
    for h in hits:
        for s in _sentences(h.chunk.text):
            key = re.sub(r"\W+", "", s.lower())
            if key in seen:
                continue
            seen.add(key)
            cands.append((s, h))
    if not cands:
        return Answer(NOT_FOUND, "not_found", [], {"path": "retrieval", "reason": "no_sentences"}), hits, smeta
    # Score each sentence with its section heading as context.
    texts = [f"{h.chunk.section_path}. {s}" if h.chunk.section_path else s for s, h in cands]
    scores = rr.score(question, texts)
    smeta.setdefault("timings", {})["sentence_ms"] = round((time.time() - t0) * 1000, 1)
    ranked = sorted(zip(scores, range(len(cands))), key=lambda x: -x[0])
    best_score = ranked[0][0]

    # Vocabulary coverage: how many informative question words exist anywhere in this workspace.
    idx, _ = load_workspace_index(db, firm_id, client_id)
    qtok = [t for t in tokenize(question) if t not in STOP]
    known = [t for t in qtok if idx.df.get(t)]
    coverage = len(known) / len(qtok) if qtok else 0.0
    threshold = CE_ANSWER_MIN if is_ce else LEX_ANSWER_MIN
    gate = {"best_sentence_score": round(float(best_score), 3), "threshold": threshold, "vocab_coverage": round(coverage, 2),
            "scorer": rr.name}
    if best_score < threshold or coverage < 0.34:
        return Answer(NOT_FOUND, "not_found", [], {"path": "retrieval", "gate": gate}), hits, smeta

    evidence: list[Evidence] = []

    def cite(i: int) -> int:
        s, h = cands[i]
        for j, e in enumerate(evidence):
            if e.chunk_id == h.chunk.id and e.quote == _short(s, 400):
                return j + 1
        evidence.append(_evidence_from_hit(h, _short(s, 400), round(float(scores[i]), 3)))
        return len(evidence)

    top_i = ranked[0][1]
    top_s, top_h = cands[top_i]

    # The thing asked about (e.g. "PAN") must exist somewhere: a question term that appears in no
    # document of the workspace and not in the chosen sentence means the evidence only matched the
    # entity name. Only a very strong match may override this.
    covered = set(tokenize(f"{top_h.chunk.section_path} {top_s}"))
    missing = [t for t in qtok if t not in covered and not idx.df.get(t) and t not in QUESTION_FILLER]
    gate["terms_absent_from_workspace"] = missing
    if missing and best_score < CE_STRONG:
        return Answer(NOT_FOUND, "not_found", [], {"path": "retrieval", "gate": gate, "reason": "asked_term_absent"}), hits, smeta

    # The best evidence explicitly says the information is NOT given → report not found, show it.
    if NEG_STATEMENT_RE.search(top_s) and CHANGE_Q.search(question):
        n = cite(top_i)
        text = f"The document states that it does not: “{_short(top_s)}” [{n}]\n\nSource: {top_h.chunk.filename}, p.{evidence[0].page}."
        return Answer(text, "answered", evidence, {"path": "retrieval", "gate": gate, "reason": "explicit_negative_statement"}), hits, smeta
    if NEG_STATEMENT_RE.search(top_s):
        n = cite(top_i)
        text = (f"{NOT_FOUND} The closest evidence explicitly says the information is not stated: “{_short(top_s)}” [{n}]")
        return Answer(text, "not_found", evidence, {"path": "retrieval", "gate": gate, "reason": "explicitly_not_stated"}), hits, smeta

    related = [i for sc, i in ranked if sc >= best_score - CE_RELATED_MARGIN and sc >= threshold - 1.0]
    top_doc = top_h.chunk.document_id

    def referenced_provisions(indices: list[int]) -> list[str]:
        """For quoted sentences that override/replace another provision, quote that provision too."""
        out = []
        for i in indices:
            s, h = cands[i]
            if not OVERRIDE_RE.search(s):
                continue
            for m in XREF_RE.finditer(s):
                found = _resolve_reference(db, firm_id, client_id, h.chunk.document_id, m.group(1), question, rr)
                if not found:
                    continue
                rs, rc, rscore = found
                if any(e.quote == _short(rs, 400) for e in evidence):
                    continue
                fake = Hit(rc, 0.0, None, 0.0, rscore, rscore)
                evidence.append(_evidence_from_hit(fake, _short(rs, 400), round(rscore, 3)))
                n = len(evidence)
                vals = _values(question, rs)
                out.append(f"- Provision referred to by [{cite(i)}] ({rc.section_path}, p.{evidence[n - 1].page}): "
                           f"“{_short(rs, 260)}” [{n}]" + (f" — states {', '.join(vals)}" if vals else ""))
        if not out:
            return []
        return ["", "Precedence: the quoted clause expressly overrides another provision, shown here for comparison:"] + out

    def other_documents() -> list[str]:
        """Statements from OTHER documents that say they change / do not change the matter (amendment check)."""
        out = []
        qset = set(_content_tokens(question))
        for sc, i in ranked:
            s, h = cands[i]
            if h.chunk.document_id == top_doc or sc < threshold - 8.0:
                continue
            if not (qset & set(tokenize(s))):
                continue
            if NEG_STATEMENT_RE.search(s) or AMEND_RE.search(s):
                n = cite(i)
                out.append(f"- “{_short(s, 260)}” [{n}] ({h.chunk.filename}, p.{evidence[n - 1].page})")
            if len(out) >= 2:
                break
        if not out:
            return []
        return ["", "Other documents in this workspace on the same point:"] + out
    vals_by_sentence = {i: _values(question, cands[i][0]) for i in related}
    distinct_vals = []
    for i in related:
        for v in vals_by_sentence[i]:
            if v not in distinct_vals:
                distinct_vals.append(v)

    # Conflict / precedence reporting.
    if len(distinct_vals) > 1:
        lines = ["The documents contain different values for this; they are listed with their sources rather than merged:"]
        shown_vals = set()
        for i in related:
            vs = [v for v in vals_by_sentence[i] if v not in shown_vals]
            if not vs:
                continue
            shown_vals.update(vs)
            s, h = cands[i]
            n = cite(i)
            where = f"p.{evidence[n - 1].page}" + (f", {h.chunk.section_path}" if h.chunk.section_path else "")
            lines.append(f"- **{', '.join(vs)}** — “{_short(s, 260)}” [{n}] ({h.chunk.filename}, {where})")
            if len(shown_vals) >= 5:
                break
        prec = []
        for sc, i in ranked[:20]:
            s, h = cands[i]
            if OVERRIDE_RE.search(s) and sc >= threshold - 2.0:
                prec.append(i)
        if prec:
            lines.append("")
            lines.append("Precedence / scope language found:")
            for i in prec[:3]:
                n = cite(i)
                lines.append(f"- “{_short(cands[i][0], 260)}” [{n}]")
        lines += referenced_provisions(related[:6]) + other_documents()
        first = evidence[0]
        lines.insert(0, f"Most relevant: **{', '.join(vals_by_sentence[related[0]]) or _short(top_s, 80)}** "
                        f"per {first.filename} p.{first.page} [1].\n")
        return Answer("\n".join(lines), "conflict", evidence,
                      {"path": "retrieval", "gate": gate, "values": distinct_vals}), hits, smeta

    # Plain answer: best sentence, plus up to two related sentences from other chunks.
    picks = [top_i]
    for i in related[1:]:
        if len(picks) >= 3:
            break
        if all(cands[i][1].chunk.id != cands[p][1].chunk.id for p in picks) or len(picks) < 2:
            if cands[i][0] != cands[top_i][0]:
                picks.append(i)
    # Sentences of the same clause that qualify the answer (overrides, exceptions, "only") are quoted too.
    same = [i for i, (cs, ch) in enumerate(cands) if ch.chunk.id == top_h.chunk.id and i != top_i]
    for i in same:
        if QUALIFIER_RE.search(cands[i][0]) and i not in picks and len(picks) < 4:
            picks.append(i)
    parts = []
    for i in picks:
        n = cite(i)
        parts.append(f"“{_short(cands[i][0], 400)}” [{n}]")
    head = evidence[0]
    loc = f"{head.filename}, p.{head.page}" + (f", {head.section_path}" if head.section_path else "")
    top_vals = _values(question, top_s)
    text = (f"**{', '.join(dict.fromkeys(top_vals))}** [1]\n\n" if top_vals else "") + f"{parts[0]}\n\nSource: {loc}."
    if len(parts) > 1:
        text += "\n\nRelated evidence:\n" + "\n".join(f"- {p}" for p in parts[1:])
    extra = referenced_provisions(picks) + other_documents()
    if extra:
        text += "\n" + "\n".join(extra)
    return Answer(text, "answered", evidence, {"path": "retrieval", "gate": gate}), hits, smeta


def answer_question(db: Session, firm_id: str, client_id: str, question: str,
                    document_ids: list[str] | None = None) -> tuple[Answer, list[Hit], dict]:
    roles = detect_roles(question)
    if roles:
        ans = answer_role_question(db, firm_id, client_id, question, roles, document_ids)
        if ans is not None:
            return ans, [], {}
    ans = answer_summary_question(db, firm_id, client_id, question, document_ids)
    if ans is not None:
        return ans, [], {}
    intent = detect_field_intent(question)
    if intent:
        ans = answer_field_question(db, firm_id, client_id, question, intent, document_ids)
        if ans is not None:
            return ans, [], {}
    return answer_from_retrieval(db, firm_id, client_id, question, document_ids)

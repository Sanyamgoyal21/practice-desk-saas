"""Hybrid retrieval, always scoped to ONE client workspace of ONE firm and to READY documents only.

  1. Workspace index: READY chunks of the client (firm_id AND client_id filter, joined to documents
     with status = READY). Built in memory per (client, index_version, embedding model) and reused
     until the version changes — a newly READY document bumps the version, so it is searchable on the
     very next query and stale indexes are never consulted.
  2. Lexical: BM25 over chunk search_text (text + section path + document context).
  3. Semantic: cosine similarity with the query embedding.
  4. Fusion: reciprocal-rank fusion of both rankings.
  5. Rerank: cross-encoder (ms-marco MiniLM) on the fused top-N, at clause level; lexical fallback.
  6. Diversity: at most `per_doc` chunks per document in the final evidence set.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Client, DocStatus, Document, DocumentChunk
from .embeddings import get_embedder

log = logging.getLogger("practice_desk.search")

STOP = set("""a an the of to in on for and or but is are was were be been being by with as at from that this these those it its
into than then there their our we you your i me my what which who whom whose when where why how does do did done can could
should would will shall may might must any all some each per not no yes if about please tell show give list find state stated
statement documents document indexed""".split())


def stem(t: str) -> str:
    for suf in ("ments", "ment", "ings", "ing", "ies", "ied", "ers", "er", "ed", "es", "s"):
        if len(t) > len(suf) + 3 and t.endswith(suf):
            return t[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
    return t


def tokenize(text: str, keep_stop: bool = False) -> list[str]:
    out = []
    for raw in re.findall(r"[a-z0-9][a-z0-9\-/\.]*[a-z0-9]|[a-z0-9]", text.lower()):
        parts = [raw] + (re.split(r"[\-/\.]", raw) if re.search(r"[\-/\.]", raw) else [])
        for p in parts:
            if not p or (not keep_stop and p in STOP):
                continue
            out.append(stem(p))
    return out


@dataclass
class IndexedChunk:
    id: str
    document_id: str
    filename: str
    doc_type: str | None
    chunk_type: str
    page: int
    section_path: str
    text: str
    context_text: str
    bbox: list | None
    line_refs: list
    tokens: list[str] = field(default_factory=list)


class WorkspaceIndex:
    def __init__(self, chunks: list[IndexedChunk], matrix: np.ndarray | None, has_vec: np.ndarray, tag: str):
        self.chunks = chunks
        self.matrix = matrix
        self.has_vec = has_vec
        self.tag = tag
        self.N = len(chunks)
        self.df: Counter = Counter()
        self.tf: list[Counter] = []
        for c in chunks:
            tf = Counter(c.tokens)
            self.tf.append(tf)
            self.df.update(tf.keys())
        self.avgdl = (sum(len(c.tokens) for c in chunks) / self.N) if self.N else 1.0

    def idf(self, t: str) -> float:
        n = self.df.get(t, 0)
        return math.log(1 + (self.N - n + 0.5) / (n + 0.5))

    def bm25(self, q_tokens: list[str], k1: float = 1.4, b: float = 0.7) -> np.ndarray:
        scores = np.zeros(self.N, dtype=np.float32)
        q = Counter(q_tokens)
        for i, (c, tf) in enumerate(zip(self.chunks, self.tf)):
            dl = len(c.tokens) or 1
            s = 0.0
            for t in q:
                f = tf.get(t)
                if f:
                    s += self.idf(t) * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / self.avgdl))
            scores[i] = s
        return scores


_INDEX_CACHE: "OrderedDict[tuple, WorkspaceIndex]" = OrderedDict()
_INDEX_LOCK = threading.Lock()
_MAX_INDEXES = 32


def load_workspace_index(db: Session, firm_id: str, client_id: str) -> tuple[WorkspaceIndex, int]:
    client = db.get(Client, client_id)
    if client is None or client.firm_id != firm_id:
        raise PermissionError("client outside firm")
    version = client.index_version
    tag = get_embedder().tag
    key = (firm_id, client_id, version, tag)
    with _INDEX_LOCK:
        idx = _INDEX_CACHE.get(key)
        if idx is not None:
            _INDEX_CACHE.move_to_end(key)
            return idx, version
    rows = db.execute(
        select(DocumentChunk, Document.filename, Document.doc_type)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.firm_id == firm_id,
            DocumentChunk.client_id == client_id,
            Document.firm_id == firm_id,
            Document.client_id == client_id,
            Document.status == DocStatus.ready.value,
        )
        .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
    ).all()
    chunks, vecs, has = [], [], []
    for ch, fname, dtype in rows:
        chunks.append(IndexedChunk(ch.id, ch.document_id, fname, dtype, ch.chunk_type, ch.page_number, ch.section_path,
                                   ch.text, ch.context_text, ch.bbox, ch.line_refs or [], tokenize(ch.search_text or ch.text)))
        if ch.embedding is not None and ch.embedding_model == tag:
            vecs.append(np.frombuffer(ch.embedding, dtype=np.float32))
            has.append(True)
        else:  # vectors from another model are bypassed (BM25 still finds the chunk)
            vecs.append(None)
            has.append(False)
    dim = next((v.shape[0] for v in vecs if v is not None), 0)
    matrix = np.stack([v if v is not None else np.zeros(dim, np.float32) for v in vecs]) if dim else None
    idx = WorkspaceIndex(chunks, matrix, np.array(has, dtype=bool), tag)
    db.expire(client)
    if db.get(Client, client_id).index_version == version:  # don't cache an index built across a version change
        with _INDEX_LOCK:
            _INDEX_CACHE[key] = idx
            while len(_INDEX_CACHE) > _MAX_INDEXES:
                _INDEX_CACHE.popitem(last=False)
    return idx, version


# ------------------------------------------------------------------ rerank
class Reranker:
    name = "lexical"

    def score(self, query: str, passages: list[str]) -> list[float]:
        q = set(tokenize(query))
        out = []
        for p in passages:
            pt = tokenize(p)
            ps = set(pt)
            cov = len(q & ps) / max(1, len(q))
            # proximity bonus: bigrams of the query appearing in passage
            qb = set(zip(tokenize(query), tokenize(query)[1:]))
            pb = set(zip(pt, pt[1:]))
            out.append(cov * 6 + len(qb & pb) * 1.5 - 3)
        return out


class CrossEncoderReranker(Reranker):
    _model = None
    _lock = threading.Lock()

    def __init__(self, model: str):
        self.model_name = model
        self.name = f"cross-encoder:{model}"

    def _get(self):
        if CrossEncoderReranker._model is None:
            with self._lock:
                if CrossEncoderReranker._model is None:
                    from fastembed.rerank.cross_encoder import TextCrossEncoder

                    s = get_settings()
                    kwargs = {"cache_dir": str(s.model_cache_dir)} if s.model_cache_dir else {}
                    CrossEncoderReranker._model = TextCrossEncoder(self.model_name, **kwargs)
        return CrossEncoderReranker._model

    def score(self, query: str, passages: list[str]) -> list[float]:
        return [float(x) for x in self._get().rerank(query, passages, batch_size=32)]


_reranker: Reranker | None = None


def get_reranker() -> Reranker:
    global _reranker
    if _reranker is None:
        s = get_settings()
        if s.reranker_provider == "cross_encoder":
            try:
                r = CrossEncoderReranker(s.reranker_model)
                r.score("warm up", ["warm up"])
                _reranker = r
            except Exception as e:  # dependency unavailable → degrade, but say so in the response meta
                log.warning("cross-encoder unavailable (%s); using lexical reranker", e)
                _reranker = Reranker()
        else:
            _reranker = Reranker()
    return _reranker


def model_tag() -> str:
    return f"{get_embedder().tag}|{get_reranker().name}"


# ------------------------------------------------------------------ search
@dataclass
class Hit:
    chunk: IndexedChunk
    bm25: float
    dense: float | None
    fused: float
    rerank: float | None
    score: float


def search(db: Session, firm_id: str, client_id: str, query: str, document_ids: list[str] | None = None,
           top_k: int = 8, per_doc: int = 3, candidates: int = 30) -> tuple[list[Hit], dict]:
    t0 = time.time()
    idx, version = load_workspace_index(db, firm_id, client_id)
    timings = {"index_ms": round((time.time() - t0) * 1000, 1)}
    allowed = np.ones(idx.N, dtype=bool)
    if document_ids:
        ds = set(document_ids)
        allowed = np.array([c.document_id in ds for c in idx.chunks], dtype=bool)
    if idx.N == 0 or not allowed.any():
        return [], {"index_version": version, "timings": timings, "searched_chunks": 0}

    qt = tokenize(query)
    t1 = time.time()
    bm = idx.bm25(qt)
    dense = np.full(idx.N, -1.0, dtype=np.float32)
    if idx.matrix is not None:
        qv = get_embedder().embed_query(query)
        dense = idx.matrix @ qv
        dense[~idx.has_vec] = -1.0
    timings["score_ms"] = round((time.time() - t1) * 1000, 1)

    order_bm = [i for i in np.argsort(-bm) if allowed[i] and bm[i] > 0][:60]
    order_dn = [i for i in np.argsort(-dense) if allowed[i] and idx.has_vec[i]][:60]
    fused: dict[int, float] = {}
    for rank, i in enumerate(order_bm):
        fused[i] = fused.get(i, 0) + 1 / (60 + rank)
    for rank, i in enumerate(order_dn):
        fused[i] = fused.get(i, 0) + 1 / (60 + rank)
    pool = sorted(fused, key=lambda i: -fused[i])[:candidates]

    t2 = time.time()
    rr = get_reranker()
    passages = [f"{idx.chunks[i].section_path}\n{idx.chunks[i].text}"[:1500] for i in pool]
    rscores = rr.score(query, passages) if pool else []
    timings["rerank_ms"] = round((time.time() - t2) * 1000, 1)

    hits = []
    for i, r in zip(pool, rscores):
        hits.append(Hit(idx.chunks[i], float(bm[i]), float(dense[i]) if idx.has_vec[i] else None, fused[i], r, r + 8 * fused[i]))
    hits.sort(key=lambda h: -h.score)
    per: Counter = Counter()
    out = []
    for h in hits:
        if per[h.chunk.document_id] >= per_doc:
            continue
        per[h.chunk.document_id] += 1
        out.append(h)
        if len(out) >= top_k:
            break
    meta = {"index_version": version, "timings": timings, "searched_chunks": int(allowed.sum()),
            "reranker": rr.name, "embedding": idx.tag}
    return out, meta


def ready_counts(db: Session, firm_id: str, client_id: str) -> tuple[int, int]:
    from sqlalchemy import func

    rows = dict(db.execute(
        select(Document.status, func.count()).where(Document.firm_id == firm_id, Document.client_id == client_id).group_by(Document.status)
    ).all())
    ready = rows.get(DocStatus.ready.value, 0)
    pending = rows.get(DocStatus.queued.value, 0) + rows.get(DocStatus.processing.value, 0)
    return ready, pending

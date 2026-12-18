"""Embedding providers. The provider `tag` (name + model + version) is stored with every chunk and is
part of the retrieval cache key, so changing models never mixes vectors or reuses stale results."""
from __future__ import annotations

import hashlib
import logging
import re
import threading

import numpy as np

from ..config import get_settings

log = logging.getLogger("practice_desk.embeddings")


class Embedder:
    tag = "base"
    dim = 0

    def embed(self, texts: list[str]) -> list[np.ndarray]:  # pragma: no cover - interface
        raise NotImplementedError

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


class HashEmbedder(Embedder):
    """Deterministic, dependency-free feature-hashing embedder (unigrams + bigrams). Used in tests and
    as an offline fallback. Weaker semantically than a neural model; BM25 carries lexical matching."""

    dim = 512
    tag = "hash-512-v1"

    def _vec(self, text: str) -> np.ndarray:
        toks = re.findall(r"[a-z0-9]+", text.lower())
        feats = toks + [a + "_" + b for a, b in zip(toks, toks[1:])]
        v = np.zeros(self.dim, dtype=np.float32)
        for f in feats:
            h = int(hashlib.md5(f.encode()).hexdigest()[:8], 16)
            v[h % self.dim] += 1.0 if (h >> 9) & 1 else -1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        return [self._vec(t) for t in texts]


class FastEmbedEmbedder(Embedder):
    _models: dict[str, object] = {}
    _lock = threading.Lock()

    def __init__(self, model: str):
        self.model_name = model
        self.tag = f"fastembed:{model}"
        self.dim = 384

    def _get(self):
        m = self._models.get(self.model_name)
        if m is None:
            with self._lock:
                m = self._models.get(self.model_name)
                if m is None:
                    from fastembed import TextEmbedding

                    s = get_settings()
                    kwargs = {"cache_dir": str(s.model_cache_dir)} if s.model_cache_dir else {}
                    m = TextEmbedding(self.model_name, **kwargs)
                    self._models[self.model_name] = m
        return m

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        out = list(self._get().embed(texts, batch_size=32))
        return [np.asarray(v, dtype=np.float32) for v in out]

    def embed_query(self, text: str) -> np.ndarray:
        m = self._get()
        if hasattr(m, "query_embed"):
            return np.asarray(next(iter(m.query_embed([text]))), dtype=np.float32)
        return self.embed([text])[0]


_instance: Embedder | None = None


def get_embedder() -> Embedder:
    global _instance
    s = get_settings()
    if _instance is None:
        if s.embedding_provider == "hash":
            _instance = HashEmbedder()
        else:
            _instance = FastEmbedEmbedder(s.embedding_model)
    return _instance


def reset_embedder() -> None:
    global _instance
    _instance = None

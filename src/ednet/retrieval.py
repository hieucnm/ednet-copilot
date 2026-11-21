"""Hybrid retrieval: BM25 (local, diacritic-insensitive) + dense vectors, fused with reciprocal rank.

BM25 runs entirely locally on raw text. Dense vectors come from an injected ``embed`` callable;
in production that callable goes through ``EmbeddingGateway`` with a corpus-level PII vault (R18),
so the text sent to the embedding API is masked. Retrieval always applies the caller's scope filter
*before* ranking, so a coordinator can never retrieve another institution's internal documents.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Iterable

from .identity import ROLE_NETWORK_ADMIN, Principal
from .ingest import Chunk
from .textutil import tokenize

Embed = Callable[[list[str]], list[list[float]]]


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    rank_bm25: int | None = None
    rank_vec: int | None = None


def allowed_scopes(principal: Principal) -> Callable[[str], bool]:
    if principal.role == ROLE_NETWORK_ADMIN:
        return lambda scope: True
    own = f"inst:{principal.institution}" if principal.institution else None
    return lambda scope: scope == "network" or (own is not None and scope == own)


class HashEmbedder:
    """Deterministic offline stand-in for an embedding model (hashed bag of tokens). Tests only."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def __call__(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for tok in tokenize(t):
                h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
                v[h % self.dim] += 1.0 if h & 1 else -1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(t)) for t in texts]
        self.len = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.len) / len(self.len)) if self.len else 1.0
        df: Counter = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def score(self, query: str, i: int) -> float:
        d, ln = self.docs[i], self.len[i]
        s = 0.0
        for t in set(tokenize(query)):
            f = d.get(t)
            if f:
                # an exact calendar date is far more specific than its common words; boost it (EN and VI forms share one token)
                s += (3.0 if t.startswith("dt") and t[2:].isdigit() else 1.0) * self.idf.get(t, 0.0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * ln / self.avg))
        return s


class Retriever:
    def __init__(self, chunks: list[Chunk], embed: Embed | None = None, rrf_k: int = 60) -> None:
        self.chunks = chunks
        self._bm25 = BM25([self.index_text(c) for c in chunks])
        self._embed = embed
        self._vecs: list[list[float]] | None = None
        self._rrf_k = rrf_k

    @staticmethod
    def index_text(c: Chunk) -> str:
        """Contextual header: a chunk far from the top of its document still knows which document and day it belongs to."""
        return f"{c.title} ({c.date})\n{c.text}"

    def build_vectors(self, batch: int = 64) -> None:
        if self._embed is None:
            return
        vecs: list[list[float]] = []
        for i in range(0, len(self.chunks), batch):
            vecs.extend(self._embed([self.index_text(c) for c in self.chunks[i : i + batch]]))
        self._vecs = vecs

    def search(self, query: str, principal: Principal, k: int = 5, mode: str = "hybrid", doc_filter: Iterable[str] | None = None) -> list[Hit]:
        ok = allowed_scopes(principal)
        docs = set(doc_filter) if doc_filter else None
        cand = [i for i, c in enumerate(self.chunks) if ok(c.scope) and (docs is None or c.doc_id in docs)]
        if not cand:
            return []
        bm = sorted(((self._bm25.score(query, i), i) for i in cand), reverse=True)
        bm_rank = {i: r for r, (s, i) in enumerate(bm, start=1) if s > 0}
        vec_rank: dict[int, int] = {}
        if mode in {"hybrid", "vector"} and self._embed is not None and self._vecs is not None:
            q = self._embed([query])[0]
            sims = sorted(((sum(a * b for a, b in zip(q, self._vecs[i])), i) for i in cand), reverse=True)
            vec_rank = {i: r for r, (s, i) in enumerate(sims, start=1)}
        fused: dict[int, float] = {}
        if mode in {"hybrid", "bm25"}:
            for i, r in bm_rank.items():
                fused[i] = fused.get(i, 0.0) + 1.0 / (self._rrf_k + r)
        if mode in {"hybrid", "vector"}:
            for i, r in vec_rank.items():
                fused[i] = fused.get(i, 0.0) + 1.0 / (self._rrf_k + r)
        top = sorted(fused.items(), key=lambda kv: -kv[1])[:k]
        return [Hit(self.chunks[i], s, bm_rank.get(i), vec_rank.get(i)) for i, s in top]

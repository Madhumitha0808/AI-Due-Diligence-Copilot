import os
import re
from typing import Dict, List

from rank_bm25 import BM25Okapi

from app.ingest import get_collection, norm

RERANK_MODEL = os.getenv("RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
MODES = ("vector", "hybrid", "hybrid_rerank")
RERANK_CANDIDATES = 15

_reranker = None
_bm25_cache: Dict[str, dict] = {}


def get_reranker():
    """Lazily load the cross-encoder reranker."""
    global _reranker
    if _reranker is None:
        from sentence_transformers import CrossEncoder

        _reranker = CrossEncoder(RERANK_MODEL)
    return _reranker


def _tokenize(text: str) -> List[str]:
    return re.findall(r"\w+", text.lower())


def _bm25_index(company: str):
    """Build/reuse a BM25 index for a company's indexed chunks."""
    col = get_collection()
    count = col.count()
    cached = _bm25_cache.get(company)
    if cached and cached["count"] == count:
        return cached

    got = col.get(where={"company": company}, include=["documents", "metadatas"])
    docs = got.get("documents") or []
    metas = got.get("metadatas") or []
    if not docs:
        return None

    entry = {
        "count": count,
        "docs": docs,
        "metas": metas,
        "bm25": BM25Okapi([_tokenize(d) for d in docs]),
    }
    _bm25_cache[company] = entry
    return entry


def vector_search(query: str, company: str, n: int = 20) -> List[dict]:
    col = get_collection()
    res = col.query(query_texts=[query], n_results=n, where={"company": company})
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    return [
        {"text": d, "source": (m or {}).get("source", "unknown")}
        for d, m in zip(docs, metas)
        if d
    ]


def bm25_search(query: str, company: str, n: int = 20) -> List[dict]:
    idx = _bm25_index(company)
    if idx is None:
        return []
    scores = idx["bm25"].get_scores(_tokenize(query))
    ranked = sorted(range(len(scores)), key=lambda i: -scores[i])[:n]
    return [
        {"text": idx["docs"][i], "source": idx["metas"][i].get("source", "unknown")}
        for i in ranked
        if scores[i] > 0
    ]


def _rrf(*ranked_lists: List[dict], k: int = 60) -> List[dict]:
    """Reciprocal Rank Fusion over one or more ranked result lists."""
    scores: Dict[str, float] = {}
    items: Dict[str, dict] = {}
    for results in ranked_lists:
        for rank, item in enumerate(results):
            key = item["text"]
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank + 1)
            items.setdefault(key, item)
    return [items[key] for key in sorted(scores, key=scores.get, reverse=True)]


def retrieve(query: str, company: str, k: int = 8, mode: str = "hybrid_rerank") -> List[dict]:
    """
    Retrieve top chunks for a company/question.

    Modes:
      - vector: dense retrieval only
      - hybrid: BM25 + dense fused with RRF
      - hybrid_rerank: hybrid + cross-encoder reranking
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")

    company_key = norm(company)
    vec = vector_search(query, company_key, n=max(k, 20))
    if mode == "vector":
        return vec[:k]

    fused = _rrf(vec, bm25_search(query, company_key, n=max(k, 20)))
    if mode == "hybrid" or not fused:
        return fused[:k]

    candidates = fused[: max(k, RERANK_CANDIDATES)]
    scores = get_reranker().predict([(query, c["text"]) for c in candidates])
    ranked = sorted(zip(candidates, scores), key=lambda x: float(x[1]), reverse=True)
    return [item for item, _ in ranked[:k]]

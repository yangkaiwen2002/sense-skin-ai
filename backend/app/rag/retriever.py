"""
Hybrid retriever for the SkinSense knowledge base: FAISS (semantic) +
BM25 (keyword) + character-level TF-IDF (exact CN/EN substrings), combined
with weighted Reciprocal Rank Fusion (RRF).

Backward compatibility contract (app/routers/rag.py depends on this):
  - `get_retriever()` returns a process-wide singleton.
  - `.query(question, top_k=3) -> list[dict]`, each dict has at least
    `id`, `title`, `category`, `content`, `score`.
  - `.format_context(entries) -> str`.
`score` is now an alias for the fused RRF score; the richer breakdown is
additionally available under `fused_score` / `retrieval_details`.

FAISS is a soft dependency: if the embedding model can't be loaded (no
network, no local cache, faiss-cpu missing, etc.) the retriever logs a
warning and continues serving BM25 + TF-IDF only — it never raises out of
`query()` because of that.
"""
from __future__ import annotations

import json
import logging
from time import perf_counter
from pathlib import Path
from typing import Optional

import numpy as np
from rank_bm25 import BM25Okapi
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.rag.embeddings import Embedder, SentenceTransformerEmbedder, build_faiss_index
from app.rag.fusion import DEFAULT_RRF_K, FusionWeights, reciprocal_rank_fusion
from app.rag.models import KnowledgeBaseError, KnowledgeEntry, RetrievalDetail, RetrievalResult
from app.rag.tokenization import tokenize
from app.rag.corpus import load_corpus, corpus_hash
from collections import Counter, defaultdict
from threading import Lock
from app.services.market_identity import normalize

logger = logging.getLogger(__name__)

_DATA_PATH = Path(__file__).parent.parent.parent / "data" / "knowledge.json"
MAX_TOP_K = 20   # hard upper bound so a bad top_k value can't blow up candidate_k / result size


def _doc_text(entry: KnowledgeEntry) -> str:
    """Corpus text shared by all three retrievers (title carries a lot of signal)."""
    return f"{entry.title} {' '.join(entry.aliases)} {entry.content}"


class _TfidfEngine:
    """Character-level TF-IDF (char_wb, 2-4 grams) — good at exact CN/EN
    substrings, abbreviations and item names, weak at paraphrase/semantics."""

    def __init__(self, ids: list[int], corpus: list[str]):
        self._ids = ids
        self._vectorizer: Optional[TfidfVectorizer] = None
        self._matrix = None
        if not corpus:
            return
        try:
            self._vectorizer = TfidfVectorizer(
                analyzer="char_wb", ngram_range=(2, 4), min_df=1, sublinear_tf=True,
            )
            self._matrix = self._vectorizer.fit_transform(corpus)
        except ValueError as exc:  # e.g. empty vocabulary
            logger.warning("TF-IDF index unavailable: %s", exc)
            self._vectorizer = None
            self._matrix = None

    @property
    def ready(self) -> bool:
        return self._vectorizer is not None

    def search(self, query: str, top_k: int, allowed_ids=None) -> list[tuple[int, float]]:
        if not self.ready or top_k <= 0:
            return []
        q_vec = self._vectorizer.transform([query])
        scores = cosine_similarity(q_vec, self._matrix).flatten()
        order = np.argsort(scores)[::-1]
        out: list[tuple[int, float]] = []
        for idx in order:
            if scores[idx] < 0.01:   # scores are sorted desc -> nothing further clears the bar
                break
            if allowed_ids is not None and self._ids[idx] not in allowed_ids:
                continue
            out.append((self._ids[idx], float(scores[idx])))
            if len(out) >= top_k:
                break
        return out


class _Bm25Engine:
    """BM25Okapi over the mixed CN/EN tokenizer — strong on keyword / term overlap."""

    def __init__(self, ids: list[int], corpus: list[str]):
        self._ids = ids
        self._bm25: Optional[BM25Okapi] = None
        if not corpus:
            return
        try:
            tokenized = [tokenize(doc) or ["<empty>"] for doc in corpus]
            self._bm25 = BM25Okapi(tokenized)
        except (ValueError, ZeroDivisionError) as exc:
            logger.warning("BM25 index unavailable: %s", exc)
            self._bm25 = None

    @property
    def ready(self) -> bool:
        return self._bm25 is not None

    def search(self, query: str, top_k: int, allowed_ids=None) -> list[tuple[int, float]]:
        if not self.ready or top_k <= 0:
            return []
        tokens = tokenize(query)
        if not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        order = np.argsort(scores)[::-1]
        out: list[tuple[int, float]] = []
        for idx in order:
            if scores[idx] <= 0:
                break
            if allowed_ids is not None and self._ids[idx] not in allowed_ids:
                continue
            out.append((self._ids[idx], float(scores[idx])))
            if len(out) >= top_k:
                break
        return out


class _FaissEngine:
    """Semantic recall via sentence-transformers + FAISS IndexFlatIP.

    Never raises: any failure during index construction is caught and
    turned into `ready == False` + `disabled_reason`, so the retriever can
    degrade to BM25 + TF-IDF.
    """

    def __init__(self, ids: list[int], corpus: list[str], embedder: Embedder, enabled: bool):
        self._index = None
        self._embedder = embedder
        self.disabled_reason: Optional[str] = None

        if not enabled:
            self.disabled_reason = "faiss disabled by configuration"
            return
        if not corpus:
            self.disabled_reason = "empty knowledge base"
            return

        try:
            self._index = build_faiss_index(ids, corpus, embedder)
        except Exception as exc:  # noqa: BLE001 - network/model/import/faiss failures all land here
            logger.warning(
                "FAISS semantic index unavailable, degrading to BM25+TF-IDF only: %s", exc
            )
            self.disabled_reason = str(exc)
            self._index = None

    @property
    def ready(self) -> bool:
        return self._index is not None

    def search(self, query: str, top_k: int) -> list[tuple[int, float]]:
        if not self.ready or top_k <= 0:
            return []
        try:
            q_vec = self._embedder.encode([query])
            return self._index.search(q_vec, top_k)
        except Exception as exc:
            # The orchestrator must exclude this engine from RRF normalization
            # for THIS request, without changing shared state for other requests.
            raise RuntimeError("semantic search unavailable") from exc


class HybridRetriever:
    """FAISS + BM25 + TF-IDF retriever over the SkinSense knowledge base, fused with RRF."""

    def __init__(
        self,
        data_path: str | Path = _DATA_PATH,
        embedder: Optional[Embedder] = None,
        enable_faiss: bool = True,
        weights: Optional[dict[str, float]] = None,
        rrf_k: int = DEFAULT_RRF_K,
        engines: tuple[str, ...] = ("tfidf", "bm25", "faiss"),
    ):
        if not engines or set(engines) - {"tfidf", "bm25", "faiss"}:
            raise ValueError("engines must contain tfidf, bm25, and/or faiss")
        self._engines = set(engines)
        self._weights = dict(weights) if weights else FusionWeights.as_dict()
        self._rrf_k = rrf_k

        self._entries_ordered: list[KnowledgeEntry] = []
        self._entries_by_id: dict[int, KnowledgeEntry] = {}
        self._load(data_path)
        self._names = defaultdict(set)
        for entry in self._entries_ordered:
            # Only canonical names, never linked collections or tournament aliases.
            names = [entry.title]
            if entry.kind == "catalog" and entry.aliases:
                names.append(entry.aliases[0])
            for name in names:
                if normalize(name):
                    self._names[normalize(name)].add(entry.id)

        ids    = [e.id for e in self._entries_ordered]
        corpus = [_doc_text(e) for e in self._entries_ordered]

        self._tfidf = _TfidfEngine(ids, corpus)
        self._bm25  = _Bm25Engine(ids, corpus)
        self._faiss = _FaissEngine(ids, corpus, embedder or SentenceTransformerEmbedder(), enable_faiss and "faiss" in self._engines)

    # ── loading ────────────────────────────────────────────────────────────
    def _load(self, path: str | Path) -> None:
        entries = load_corpus(path)
        self.corpus_sha256 = corpus_hash(path)
        self._entries_ordered = entries
        self._entries_by_id = {e.id: e for e in entries}

    # ── introspection ─────────────────────────────────────────────────────
    @property
    def active_retrievers(self) -> list[str]:
        """Which of the three engines actually initialised successfully."""
        active = []
        if self._tfidf.ready and "tfidf" in self._engines:
            active.append("tfidf")
        if self._bm25.ready and "bm25" in self._engines:
            active.append("bm25")
        if self._faiss.ready:
            active.append("faiss")
        return active

    @property
    def faiss_disabled_reason(self) -> Optional[str]:
        return self._faiss.disabled_reason

    # ── query ─────────────────────────────────────────────────────────────
    def query(self, question: str, top_k: int = 3) -> list[dict]:
        return self.search(question, top_k)["results"]

    def search(self, question: str, top_k: int = 3, *, mode=None, category=None,
               kind=None, source_type=None, offset=0, browse=False) -> dict:
        """Return up to `top_k` fused hits for `question`.

        Empty questions or an empty knowledge base return empty results rather than
        raising — callers that need a hard validation error (e.g. the HTTP
        API) should check the input themselves before calling this.
        """
        started = perf_counter()
        meta = {"active_retrievers": [], "unavailable_retrievers": [],
                "corpus_size": len(self._entries_ordered), "elapsed_ms": 0.0,
                "total": 0, "offset": offset, "corpus_sha256": self.corpus_sha256}
        allowed_ids = {e.id for e in self._entries_ordered
                       if (not category or e.category == category)
                       and (not kind or e.kind == kind)
                       and (not source_type or e.source_type == source_type)}
        if browse and not question.strip():
            entries = [e for e in self._entries_ordered if e.id in allowed_ids]
            meta.update(total=len(entries))
            return {"results": [dict(id=e.id, title=e.title, category=e.category,
                                      content=e.content, **e.metadata()) for e in entries[offset:offset+top_k]], "meta":meta}
        if not question or not question.strip() or not self._entries_ordered:
            return {"results": [], "meta": meta}

        top_k = max(1, min(top_k, 50 if browse else MAX_TOP_K))
        candidate_k = len(allowed_ids) if browse else max(top_k * 4, 10)
        if mode not in (None, 'bm25', 'tfidf', 'lexical_rrf'):
            raise ValueError('unsupported retrieval mode')
        engines = self._engines if mode is None else ({'bm25','tfidf'} if mode == 'lexical_rrf' else {mode})
        # Character n-grams alone can turn arbitrary English gibberish into hits.
        # Require an indexed keyword for lexical-only requests, never for FAISS.
        if 'faiss' not in engines and self._bm25._bm25 and not any(
                t in self._bm25._bm25.idf for t in tokenize(question)):
            meta['active_retrievers'] = [name for name in ('tfidf','bm25') if name in engines]
            return {'results':[], 'meta':meta}

        ranked_lists: dict[str, list[tuple[int, float]]] = {}
        if self._tfidf.ready and "tfidf" in engines:
            ranked_lists["tfidf"] = self._tfidf.search(question, candidate_k, allowed_ids)
        if self._bm25.ready and "bm25" in engines:
            ranked_lists["bm25"] = self._bm25.search(question, candidate_k, allowed_ids)
        if self._faiss.ready and 'faiss' in engines:
            try:
                ranked_lists["faiss"] = [r for r in self._faiss.search(question, candidate_k) if r[0] in allowed_ids]
            except RuntimeError:
                logger.warning("FAISS query failed; using lexical retrieval for this request")
                meta["unavailable_retrievers"].append("faiss")
        elif "faiss" in engines:
            meta["unavailable_retrievers"].append("faiss")

        if not ranked_lists:
            return {"results": [], "meta": meta}

        # Promote an exact entity within lexical candidates *before* RRF.
        # Raw scores remain intact and the displayed ranks explain the fusion.
        exact = self._names.get(normalize(question), set()) & allowed_ids
        if exact:
            for engine, hits in ranked_lists.items():
                if engine in ("tfidf", "bm25"):
                    hits.sort(key=lambda hit: hit[0] not in exact)
        fused_hits = reciprocal_rank_fusion(ranked_lists, self._weights, k=self._rrf_k)
        active = list(ranked_lists)

        results: list[dict] = []
        for hit in fused_hits[offset:offset+top_k]:
            entry = self._entries_by_id.get(hit.doc_id)
            if entry is None:
                continue
            detail = RetrievalDetail(active_retrievers=active)
            for name, info in hit.per_retriever.items():
                setattr(detail, f"{name}_rank", info["rank"])
                setattr(detail, f"{name}_score", info["score"])
            result = RetrievalResult(
                id=entry.id,
                title=entry.title,
                category=entry.category,
                content=entry.content,
                fused_score=round(hit.fused_score, 6),
                retrieval_details=detail,
            )
            results.append({**result.to_dict(), **entry.metadata(), "exact_name": entry.id in exact})
        meta.update(active_retrievers=active, total=len(fused_hits), elapsed_ms=round((perf_counter() - started) * 1000, 3))
        return {"results": results, "meta": meta}

    def statistics(self):
        entries = self._entries_ordered
        sources = {s['id']: {**s, 'entries':0} for e in entries for s in e.sources}
        for e in entries:
            for source in e.sources:
                sources[source['id']]['entries'] += 1
        return {"total": len(entries), "guides": sum(e.kind=='guide' for e in entries),
                "catalog": sum(e.kind=='catalog' for e in entries),
                "sources": list(sources.values()), "source_count": len(sources),
                "categories": dict(Counter(e.category for e in entries)),
                "source_types": dict(Counter(e.source_type for e in entries)),
                "review_due": sum(e.metadata()['review_due'] for e in entries),
                "reviewed_at": max((e.reviewed_at for e in entries if e.reviewed_at),default=None),
                "active_retrievers": self.active_retrievers, "corpus_sha256": self.corpus_sha256}

    def format_context(self, entries: list[dict]) -> str:
        """Format retrieved entries into a context block for the prompt. Unchanged
        from the original TF-IDF-only retriever's contract."""
        if not entries:
            return "（未找到相关知识库内容）"
        parts = []
        for i, e in enumerate(entries, 1):
            provenance = f"来源类型：{e.get('source_type','unknown')}；证据状态：{e.get('evidence_status','unverified')}；核验日期：{e.get('reviewed_at') or '未知'}；待复核：{e.get('review_due',True)}"
            links = '\n'.join(s['url'] for s in e.get('sources', []))
            parts.append(f"[知识 {i}] {e['title']}\n{provenance}\n{e['content']}\n{links}")
        return "\n\n".join(parts)


# Backward-compat alias: earlier code referred to this class as `Retriever`.
Retriever = HybridRetriever


# Singleton — built once per process on first use, exactly like the old retriever.
_retriever: Optional[HybridRetriever] = None
_init_lock = Lock()


def get_retriever() -> HybridRetriever:
    global _retriever
    if _retriever is not None:
        return _retriever
    with _init_lock:
        if _retriever is not None:
            return _retriever
        from app.config import settings
        _retriever = HybridRetriever(
            embedder=SentenceTransformerEmbedder(settings.RAG_EMBEDDING_MODEL),
            enable_faiss=settings.RAG_ENABLE_FAISS,
        )
    return _retriever

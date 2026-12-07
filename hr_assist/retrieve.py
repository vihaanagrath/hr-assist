"""RAG step 5: find the passages that answer a question.

Two searches run side by side and their rankings are merged:
  * dense search   - compares meaning, using embeddings stored in Chroma
  * keyword search - BM25, which catches exact terms such as "comp-off", "L4" or "section 9"
The merge is reciprocal rank fusion: score = 1/(60 + dense rank) + 1/(60 + keyword rank).
"""
import json
import re
from dataclasses import dataclass, field

from rank_bm25 import BM25Okapi

from . import config
from .index import get_collection, get_embedder
from .ingest import Chunk

STOPWORDS = set("a an the is are was were be to of in on for and or do does did i my me we you your can could "
                "what when how many much it this that with at by from as if will would should have has am "
                "get about there any please tell".split())


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9₹]+", text.lower()) if t not in STOPWORDS]


@dataclass
class Hit:
    chunk: Chunk
    dense_rank: int | None = None
    dense_sim: float | None = None
    bm25_rank: int | None = None
    bm25_score: float | None = None
    rrf: float = 0.0


@dataclass
class RetrievalResult:
    query: str
    hits: list[Hit] = field(default_factory=list)
    confident: bool = False
    top_similarity: float = 0.0
    reason: str = ""
    filters: str = ""


class Retriever:
    def __init__(self):
        if not config.chunks_file().exists():
            from .index import build_index
            build_index()
        self.chunks = [Chunk(**c) for c in json.loads(config.chunks_file().read_text(encoding="utf-8"))]
        self.by_id = {c.chunk_id: c for c in self.chunks}
        self.collection = get_collection()
        self.embedder = get_embedder()
        self.bm25 = BM25Okapi([tokenize(c.search_text) for c in self.chunks])

    def _allowed(self, c: Chunk, current_only: bool, include_fixtures: bool) -> bool:
        if c.is_fixture and not include_fixtures:
            return False
        if current_only and c.status != "Current":
            return False
        return True

    def search(self, query: str, current_only: bool = True, include_fixtures: bool = False,
               top_k: int = config.TOP_K) -> RetrievalResult:
        # Metadata filter: by default only approved, current documents can be found at all.
        conditions = []
        if current_only:
            conditions.append({"status": "Current"})
        if not include_fixtures:
            conditions.append({"is_fixture": False})
        where = None if not conditions else conditions[0] if len(conditions) == 1 else {"$and": conditions}

        # 1) dense search in the vector store
        q_vec = next(iter(self.embedder.query_embed(query))).tolist()
        res = self.collection.query(query_embeddings=[q_vec], n_results=config.CANDIDATES, where=where)
        hits: dict[str, Hit] = {}
        for rank, (cid, dist) in enumerate(zip(res["ids"][0], res["distances"][0]), 1):
            hits[cid] = Hit(chunk=self.by_id[cid], dense_rank=rank, dense_sim=round(1 - dist, 3))

        # 2) keyword search
        scores = self.bm25.get_scores(tokenize(query))
        ranked = sorted(((s, c) for s, c in zip(scores, self.chunks)
                         if s > 0 and self._allowed(c, current_only, include_fixtures)),
                        key=lambda x: -x[0])[:config.CANDIDATES]
        for rank, (score, c) in enumerate(ranked, 1):
            hit = hits.setdefault(c.chunk_id, Hit(chunk=c))
            hit.bm25_rank, hit.bm25_score = rank, round(float(score), 2)

        # 3) reciprocal rank fusion
        for h in hits.values():
            h.rrf = round(sum(1 / (config.RRF_K + r) for r in (h.dense_rank, h.bm25_rank) if r), 5)
        ordered = sorted(hits.values(), key=lambda h: -h.rrf)[:top_k]

        # 4) confidence gate: is the best semantic match close enough to trust?
        top_sim = max((h.dense_sim or 0) for h in hits.values()) if hits else 0.0
        confident = top_sim >= config.MIN_DENSE_SIM
        reason = (f"best similarity {top_sim:.2f} is at or above the threshold {config.MIN_DENSE_SIM}" if confident
                  else f"best similarity {top_sim:.2f} is below the threshold {config.MIN_DENSE_SIM}")
        filt = ("status = Current" if current_only else "any status") + \
               (", fixtures included" if include_fixtures else ", approved knowledge base only")
        return RetrievalResult(query=query, hits=ordered, confident=confident,
                               top_similarity=top_sim, reason=reason, filters=filt)

    def search_multi(self, queries: list[str], current_only: bool = True,
                     include_fixtures: bool = False) -> RetrievalResult:
        """A question with several parts is searched once per part, and the results are interleaved,
        so that one topic cannot crowd the other out of the passages the model sees."""
        results = [self.search(q, current_only, include_fixtures, top_k=4) for q in queries]
        merged, seen = [], set()
        for rank in range(4):
            for r in results:
                if rank < len(r.hits) and r.hits[rank].chunk.chunk_id not in seen:
                    seen.add(r.hits[rank].chunk.chunk_id)
                    merged.append(r.hits[rank])
        best = max(results, key=lambda r: r.top_similarity)
        return RetrievalResult(query=" | ".join(queries), hits=merged[:config.TOP_K + (2 if len(queries) <= 2 else 4)],
                               confident=any(r.confident for r in results),
                               top_similarity=best.top_similarity, reason=best.reason, filters=best.filters)

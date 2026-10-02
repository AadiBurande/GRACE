"""
Phase 2 retrieval comparison: embedding models × reranker, measured by hit rate.

For each OLD evaluation question (eval_set.json + heldout_set.json v1 — never
the frozen held-out v3), a configuration retrieves its final top 8 passages
and we check whether they contain the reference answer: every key term (any
of its "|" alternatives) must appear in the retrieved text. Questions whose
key terms can't be found by retrieval ("no", meta answers) are skipped.

Two paths, both measured:
  baseline  dense top-k over the whole index (k = 8, or 20 → rerank → 8): what mode A uses
  grace     GRACE's vector tool (company and year filters, per-company queries,
            sentence widening; query expansion off so only the stack differs)

Cost is measured too: seconds per query (the reranker runs on the CPU) and
peak RAM of this process per configuration (the reranker lives in it). The
reranker is loaded once before timing; its load time is reported separately.

Reranker scores are cached per (question, passage) pair — exact, since a
pair's score does not depend on which index retrieved it — so passages that
the baseline and GRACE (or two indexes) both retrieve are scored once. The
uncached cost is reported per scored pair.

Usage (from backend/):
    poetry run python ../scripts/eval_retrieval.py
    poetry run python ../scripts/eval_retrieval.py --resume eval/results/<stamp>_retrieval   # skip finished configs
Writes backend/eval/results/<stamp>_retrieval/{hits.json, summary.json, rerank_cache.json}.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402
from app.evaluation.resources import ResourceMonitor  # noqa: E402
from app.tools import vector_search_tool as vs  # noqa: E402
from app.vector import reranker  # noqa: E402
from app.vector.chroma_client import chroma_client  # noqa: E402
from app.llm.ollama_provider import OllamaProvider  # noqa: E402

TOP_N = 8
QWEN3_QUERY = ("Instruct: Given a question about a company's SEC filings, retrieve passages that answer "
               "the question\nQuery: ")
EMBEDDINGS = {
    "nomic-embed-text": {"collection": "graphrag_chunks_v2", "query": "search_query: ",
                         "document": "search_document: "},
    "qwen3-embedding:0.6b": {"collection": "graphrag_chunks_qwen3emb", "query": QWEN3_QUERY, "document": ""},
    "embeddinggemma": {"collection": "graphrag_chunks_embgemma", "query": "task: search result | query: ",
                       "document": "title: none | text: "},
}
_META_TERMS = {"no", "could be|which company|name|interpreting"}
# Header of each passage in the vector tool's output: "  [3] (similarity=0.71) DOC-… | section | pages 4-5"
_PASSAGE_HEADER = re.compile(r"^\s*\[\d+\] \(similarity=.*$", re.M)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def load_questions() -> list[dict]:
    items = []
    for name in ("eval_set.json", "heldout_set.json"):
        data = json.loads((ROOT / "backend" / "data" / "evaluation" / name).read_text(encoding="utf-8"))
        for it in data["items"]:
            terms = [t for t in it.get("key_terms", []) if t.lower() not in _META_TERMS]
            if terms:
                items.append({"id": it["id"], "question": it["question"], "category": it["category"],
                              "terms": terms})
    return items


class RerankCache:
    """Reranker scores per (question, passage); only unseen pairs reach the cross-encoder."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.scores: dict[str, float] = (json.loads(path.read_text(encoding="utf-8"))
                                         if path and path.exists() else {})
        self.pairs_scored, self.cache_hits, self.seconds = 0, 0, 0.0

    @staticmethod
    def key(query: str, doc: str) -> str:
        return hashlib.sha1(f"{query}\x00{doc}".encode("utf-8")).hexdigest()

    async def __call__(self, query: str, documents: list[str]) -> list[float]:
        keys = [self.key(query, d) for d in documents]
        todo: dict[str, str] = {}
        for k, d in zip(keys, documents):
            if k not in self.scores:
                todo.setdefault(k, d)
        self.cache_hits += len(documents) - len(todo)
        if todo:
            started = time.time()
            fresh = await reranker.rerank_scores(query, list(todo.values()))
            self.seconds += time.time() - started
            self.pairs_scored += len(todo)
            self.scores.update(zip(todo.keys(), fresh))
        return [self.scores[k] for k in keys]

    def take_stats(self) -> dict:
        out = {"rerank_pairs_scored": self.pairs_scored, "rerank_cache_hits": self.cache_hits,
               "seconds_per_scored_pair": round(self.seconds / self.pairs_scored, 3) if self.pairs_scored else None}
        self.pairs_scored, self.cache_hits, self.seconds = 0, 0, 0.0
        return out

    def save(self) -> None:
        if self.path:
            self.path.write_text(json.dumps(self.scores), encoding="utf-8")


CACHE = RerankCache()


def coverage(texts: list[str], terms: list[str]) -> tuple[bool, float]:
    blob = _norm(" ".join(texts))
    found = [any(_norm(alt) in blob for alt in t.split("|")) for t in terms]
    return all(found), sum(found) / len(found)


async def baseline_passages(question: str, embed_model: str, cfg: dict, rerank: bool) -> list[str]:
    emb = (await OllamaProvider(embed_model=embed_model).embed([cfg["query"] + question]))[0]
    coll = chroma_client.get_or_create_collection(name=cfg["collection"])
    k = settings.rerank_candidates if rerank else TOP_N
    res = coll.query(query_embeddings=[emb], n_results=k, include=["documents"])
    docs = res["documents"][0]
    if rerank:
        scores = await CACHE(question, docs)
        docs = [docs[i] for i in sorted(range(len(docs)), key=lambda i: scores[i], reverse=True)[:TOP_N]]
    return docs[:TOP_N]


def split_passages(content: str) -> list[str]:
    """The passages exactly as the answer model sees them (a passage may span several lines)."""
    return [p.strip() for p in _PASSAGE_HEADER.split(content)[1:]]


async def grace_passages(question: str) -> list[str]:
    r = await vs.run_vector_search(question)
    return split_passages(r.content)[:TOP_N]


async def run_config(embed_model: str, rerank: bool, questions: list[dict]) -> dict:
    cfg = EMBEDDINGS[embed_model]
    # Point GRACE's vector tool at this index and stack
    settings.embed_model = embed_model
    settings.embed_query_prefix, settings.embed_document_prefix = cfg["query"], cfg["document"]
    settings.chroma_collection_name = cfg["collection"]
    chroma_client.collection_name = cfg["collection"]
    settings.rerank_provider = "local" if rerank else "none"
    rows, times = [], {"baseline": [], "grace": []}
    monitor = ResourceMonitor()
    monitor.__enter__()
    for q in questions:
        row = {"id": q["id"], "category": q["category"]}
        for path, fn in (("baseline", lambda: baseline_passages(q["question"], embed_model, cfg, rerank)),
                         ("grace", lambda: grace_passages(q["question"]))):
            started = time.time()
            passages = await fn()
            times[path].append(time.time() - started)
            hit, recall = coverage(passages, q["terms"])
            row[path] = {"hit": hit, "term_recall": round(recall, 3)}
        rows.append(row)
    monitor.__exit__()
    summary = {}
    for path in ("baseline", "grace"):
        summary[path] = {
            "hit_rate": round(sum(r[path]["hit"] for r in rows) / len(rows), 3),
            "term_recall": round(statistics.mean(r[path]["term_recall"] for r in rows), 3),
            "seconds_per_query": round(statistics.mean(times[path]), 2),
        }
    res = monitor.report()
    summary["peak_python_rss_gb"] = res["peak"].get("python_rss_gb")
    summary["lowest_free_ram_gb"] = res["peak"].get("min_ram_available_gb")
    if rerank:
        # seconds_per_query above is lowered by cache hits; this is the cross-encoder's real cost
        summary["rerank"] = CACHE.take_stats()
        CACHE.save()
    return {"embed_model": embed_model, "rerank": rerank, "questions": len(rows), "summary": summary, "rows": rows}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--resume", type=Path, help="Run directory whose finished configs are kept")
    args = parser.parse_args()
    settings.retrieval_query_expansion = False     # compare the stacks, not the HyDE step
    chroma_client.connect()
    questions = load_questions()
    available = {c.name for c in chroma_client.client.list_collections()}
    out_dir = args.resume or ROOT / "backend" / "eval" / "results" / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_retrieval")
    out_dir.mkdir(parents=True, exist_ok=True)
    hits_path = out_dir / "hits.json"
    results = json.loads(hits_path.read_text(encoding="utf-8")) if hits_path.exists() else []
    done = {(r["embed_model"], r["rerank"]) for r in results}
    CACHE.path = out_dir / "rerank_cache.json"
    if CACHE.path.exists():
        CACHE.scores = json.loads(CACHE.path.read_text(encoding="utf-8"))
    vs.rerank_scores = CACHE           # GRACE's vector tool reranks through the same cache
    import psutil
    rss0 = psutil.Process().memory_info().rss / 1e9
    started = time.time()
    reranker._local_model(settings.rerank_model)        # load once, outside the timed queries
    load = {"model": settings.rerank_model, "load_seconds": round(time.time() - started, 1),
            "ram_gb": round(psutil.Process().memory_info().rss / 1e9 - rss0, 2)}
    print(f"reranker loaded: {load}", flush=True)
    for embed_model, cfg in EMBEDDINGS.items():
        if cfg["collection"] not in available:
            print(f"skip {embed_model}: collection {cfg['collection']} not built", flush=True)
            continue
        for rerank in (False, True):
            if (embed_model, rerank) in done:
                print(f"{embed_model:22} rerank={str(rerank):5} kept from {hits_path}", flush=True)
                continue
            r = await run_config(embed_model, rerank, questions)
            results.append(r)
            print(f"{embed_model:22} rerank={str(rerank):5} baseline={r['summary']['baseline']} "
                  f"grace={r['summary']['grace']}", flush=True)
            (out_dir / "hits.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    summary = [{k: r[k] for k in ("embed_model", "rerank", "questions", "summary")} for r in results]
    (out_dir / "summary.json").write_text(json.dumps({"reranker": load, "configs": summary}, indent=1),
                                          encoding="utf-8")
    print(f"\n{len(questions)} questions. Results: {out_dir}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())

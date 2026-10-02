"""
Cross-encoder reranking of retrieval candidates — the rerank model role.

Dense retrieval returns the top RERANK_CANDIDATES chunks; a cross-encoder
reads each (question, chunk) pair and the best RERANK_TOP_N are kept.
The same reranker serves the baseline and GRACE, so their retrieval stays
comparable.

Providers: "none" (off), "local" (sentence-transformers CrossEncoder on the
CPU, e.g. BAAI/bge-reranker-v2-m3) and "llamacpp" (a llama.cpp server's
/v1/rerank endpoint).
"""

from __future__ import annotations

import asyncio
import math
import time
from functools import lru_cache
from typing import Any, List

from app.config.settings import settings
from app.utils.logging import get_logger

logger = get_logger(__name__)


def reranker_enabled() -> bool:
    return (settings.rerank_provider or "none").lower() not in ("", "none", "off")


@lru_cache(maxsize=2)
def _local_model(name: str) -> Any:
    from sentence_transformers import CrossEncoder

    started = time.time()
    model = CrossEncoder(name, device="cpu", max_length=512)
    logger.info("reranker_loaded", model=name, seconds=round(time.time() - started, 1))
    return model


def _to_unit(scores: List[float]) -> List[float]:
    """Scores in [0, 1] (raw logits from some models go through a sigmoid)."""
    if all(0.0 <= s <= 1.0 for s in scores):
        return scores
    return [1.0 / (1.0 + math.exp(-s)) for s in scores]


async def rerank_scores(query: str, documents: List[str]) -> List[float]:
    """Relevance of each document to the query, in input order, in [0, 1]."""
    if not documents:
        return []
    started = time.time()
    provider = settings.rerank_provider.lower()
    if provider == "local":
        model = _local_model(settings.rerank_model)
        pairs = [(query, d) for d in documents]
        raw = await asyncio.get_running_loop().run_in_executor(
            None, lambda: model.predict(pairs, batch_size=8, show_progress_bar=False))
        scores = _to_unit([float(x) for x in raw])
    elif provider == "llamacpp":
        from app.llm.openai_compat_provider import OpenAICompatProvider

        client = OpenAICompatProvider(base_url=settings.rerank_base_url, model=settings.rerank_model)
        scores = _to_unit(await client.rerank(query, documents))
    else:
        raise ValueError(f"unknown rerank provider {settings.rerank_provider!r}")
    logger.info("reranked", candidates=len(documents), seconds=round(time.time() - started, 2))
    return scores

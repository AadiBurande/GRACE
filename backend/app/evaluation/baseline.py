"""
Vector-only baseline (ablation mode A) — the comparison point for the agent.

Same corpus, same ChromaDB index, plain retrieve-top-k → stuff → answer.
No decomposition, graph, escalation, vision, section boosting or claim
validation: exactly what a basic RAG pipeline over these filings would do.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List

from app.config.settings import settings
from app.llm.provider import get_llm_provider
from app.vector.chroma_client import chroma_client

TOP_K = 8
CONTEXT_CHARS = 700  # per chunk; 8 × 700 chars fits the 4096-token window with room to answer

_SYSTEM = (
    "You answer questions about SEC filings using only the provided context. "
    "If the context does not contain the answer, say you cannot find it."
)


@dataclass
class BaselineResult:
    answer: str
    contexts: List[str]
    context_meta: List[Dict[str, Any]] = field(default_factory=list)
    latency_s: float = 0.0


async def answer_baseline(question: str, top_k: int = TOP_K) -> BaselineResult:
    started = time.time()
    llm = get_llm_provider()
    embedding = (await llm.embed([settings.embedding_query_prefix + question]))[0]

    if chroma_client._client is None:  # noqa: SLF001 — connect lazily outside the API lifespan
        chroma_client.connect()
    collection = chroma_client.get_or_create_collection()
    res = collection.query(query_embeddings=[embedding], n_results=top_k,
                           include=["documents", "metadatas"])
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]

    context = "\n\n".join(
        f"[{i + 1}] {m.get('document_id', '')} | {m.get('section', '')}\n{d[:CONTEXT_CHARS]}"
        for i, (d, m) in enumerate(zip(docs, metas))
    )
    answer = await llm.generate(
        prompt=f"Context:\n{context}\n\nQuestion: {question}\n\nAnswer concisely using only the context.",
        system_prompt=_SYSTEM,
        temperature=0.1,
        max_tokens=400,
    )
    return BaselineResult(
        answer=answer.strip(),
        contexts=list(docs),
        context_meta=[{"document_id": m.get("document_id"), "section": m.get("section")} for m in metas],
        latency_s=round(time.time() - started, 1),
    )

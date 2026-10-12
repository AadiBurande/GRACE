"""
RAGAS metrics — faithfulness, answer relevancy, context precision.

Implemented here following the RAGAS definitions (Es et al., 2023; ragas docs)
rather than through the `ragas` package: ragas 0.3.1 fails to import against
the installed langchain-community 0.4 (it imports the removed
`langchain_community.chat_models.vertexai`), and pinning langchain back would
risk the LangGraph orchestrator. The judge is the same local model the system
uses (qwen2.5:7b via Ollama); embeddings are nomic-embed-text. Report these as
"RAGAS metrics (reimplemented, local judge)".

  faithfulness       = supported statements / statements in the answer
  answer_relevancy   = mean cosine(question, questions generated from the answer)
  context_precision  = Σ_k (precision@k · v_k) / #relevant contexts, v_k = context k
                       useful for the reference answer (rank-aware, as in RAGAS)
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from app.llm.provider import get_judge_provider

RAGAS_EMBED_MODEL = "nomic-embed-text"

MAX_CONTEXTS = 8
CONTEXT_CHARS = 500
_SYSTEM = "You evaluate answers about SEC filings. Respond with valid JSON only."


class _Statements(BaseModel):
    statements: List[str] = Field(default_factory=list)


class _Verdicts(BaseModel):
    verdicts: List[Literal["yes", "no"]] = Field(default_factory=list)


class _Questions(BaseModel):
    questions: List[str] = Field(default_factory=list)


def _contexts_block(contexts: List[str]) -> str:
    return "\n".join(f"[{i + 1}] {c[:CONTEXT_CHARS]}" for i, c in enumerate(contexts[:MAX_CONTEXTS]))


async def faithfulness(answer: str, contexts: List[str]) -> Optional[float]:
    if not answer.strip() or not contexts:
        return None
    llm = get_judge_provider()
    stmts = await llm.generate_structured(
        prompt=(
            f"Answer:\n{answer[:2000]}\n\nBreak the answer into at most 8 short, self-contained factual "
            'statements. Return JSON: {"statements": ["<statement>", ...]}'
        ),
        output_model=_Statements, system_prompt=_SYSTEM, temperature=0.0, max_tokens=500,
    )
    statements = [s for s in stmts.statements if s.strip() and "<" not in s][:8]
    if not statements:
        return None
    numbered = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(statements))
    verdicts = await llm.generate_structured(
        prompt=(
            f"Context:\n{_contexts_block(contexts)}\n\nStatements:\n{numbered}\n\n"
            f"For each of the {len(statements)} statements, in order, answer \"yes\" if the context "
            'directly supports it, otherwise "no". Return JSON: {"verdicts": ["yes" or "no", ...]}'
        ),
        output_model=_Verdicts, system_prompt=_SYSTEM, temperature=0.0, max_tokens=200,
    )
    v = verdicts.verdicts[: len(statements)]
    if not v:
        return None
    return round(sum(1 for x in v if x == "yes") / len(statements), 3)


def _cosine(a: List[float], b: List[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


async def generated_questions(answer: str, n: int = 3) -> List[str]:
    """The judge's half of answer relevancy: questions this answer would answer."""
    if not answer.strip():
        return []
    llm = get_judge_provider()
    gen = await llm.generate_structured(
        prompt=(
            f"Answer:\n{answer[:2000]}\n\nWrite {n} different questions that this answer would answer. "
            'Return JSON: {"questions": ["<question>", ...]}'
        ),
        output_model=_Questions, system_prompt=_SYSTEM, temperature=0.0, max_tokens=300,
    )
    return [q for q in gen.questions if q.strip() and "<" not in q][:n]


async def question_similarity(question: str, questions: List[str]) -> Optional[float]:
    """The embedder's half: mean cosine similarity between the question and the generated ones."""
    if not questions:
        return None
    # Fixed embedder (nomic-embed-text, no prefix — as in the v1/v2 runs) so the score
    # doesn't change with the retrieval embedding model being compared
    from app.llm.ollama_provider import OllamaProvider
    vectors = await OllamaProvider(embed_model=RAGAS_EMBED_MODEL).embed([question, *questions])
    return round(sum(_cosine(vectors[0], v) for v in vectors[1:]) / len(questions), 3)


async def answer_relevancy(question: str, answer: str, n: int = 3) -> Optional[float]:
    return await question_similarity(question, await generated_questions(answer, n))


async def context_precision(question: str, reference: str, contexts: List[str]) -> Optional[float]:
    ctx = contexts[:MAX_CONTEXTS]
    if not ctx:
        return None
    verdicts = await get_judge_provider().generate_structured(
        prompt=(
            f"Question: {question}\nReference answer: {reference}\n\nContexts:\n{_contexts_block(ctx)}\n\n"
            f"For each of the {len(ctx)} contexts, in order, answer \"yes\" if it contains information "
            'useful for arriving at the reference answer, otherwise "no". '
            'Return JSON: {"verdicts": ["yes" or "no", ...]}'
        ),
        output_model=_Verdicts, system_prompt=_SYSTEM, temperature=0.0, max_tokens=200,
    )
    v = [x == "yes" for x in verdicts.verdicts[: len(ctx)]]
    relevant = sum(v)
    if not v or not relevant:
        return 0.0 if v else None
    score, hits = 0.0, 0
    for k, useful in enumerate(v, 1):
        if useful:
            hits += 1
            score += hits / k
    return round(score / relevant, 3)


async def ragas_scores(question: str, answer: str, contexts: List[str], reference: str) -> Dict[str, Any]:
    """All three metrics; a metric whose judge call fails is recorded as None."""
    out: Dict[str, Any] = {}
    for name, coro in (
        ("faithfulness", faithfulness(answer, contexts)),
        ("answer_relevancy", answer_relevancy(question, answer)),
        ("context_precision", context_precision(question, reference, contexts)),
    ):
        try:
            out[name] = await coro
        except Exception as e:
            out[name] = None
            out[f"{name}_error"] = str(e)[:200]
    return out

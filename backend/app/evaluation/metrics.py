"""
Evaluation metrics (Master Build Prompt Phase 8).

Deterministic:
  - key_term_recall: share of an item's key terms present in the answer
  - tool_selection_accuracy: agent's first-choice tools vs. the item's ideal_path
  - escalation_catch_rate: of sub-questions whose first tool scored below the
    confidence threshold, the share the cascade recovered (final >= threshold)
LLM-judged:
  - answer_correctness: correct / partial / incorrect against the expected answer
    (categorical, so the judge can't anchor on a copied number)
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Literal, Optional

from pydantic import BaseModel, Field

from app.config.settings import settings
from app.llm.provider import get_judge_provider

# "no" as a key term means the answer must say there is none ("no overlap", "do not share")
_NEGATIVE = re.compile(r"\b(no|none|not|neither|nor)\b", re.IGNORECASE)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("&amp;", "&").replace("’", "'")).lower()


def key_term_recall(answer: str, key_terms: Iterable[str]) -> Optional[float]:
    terms = list(key_terms)
    if not terms:
        return None
    a = _norm(answer)
    hits = 0
    for term in terms:
        if term.lower() == "no":
            hits += bool(_NEGATIVE.search(answer))
        else:
            # "34,639|34.6 billion": any alternative counts (rounded figures, name variants)
            hits += any(_norm(alt) in a for alt in term.split("|"))
    return round(hits / len(terms), 3)


def first_choice_tools(tool_history: List[Dict[str, Any]]) -> List[str]:
    """The tool the agent chose first for each sub-question (attempt 1), in order."""
    seen: Dict[str, str] = {}
    for entry in tool_history:
        if entry.get("attempt") == 1 and entry.get("sub_question_id") not in seen:
            seen[entry["sub_question_id"]] = entry.get("tool", "")
    return list(seen.values())


def tool_selection_accuracy(actual: List[str], ideal: List[str]) -> Optional[float]:
    """Multiset overlap of first-choice tools with the ideal path, normalised by the longer list.

    [graph, vector] vs ideal [graph, vector] = 1.0; [vector] vs [graph, vector] = 0.5.
    """
    if not ideal:
        return None
    if not actual:
        return 0.0
    overlap = sum((Counter(actual) & Counter(ideal)).values())
    return round(overlap / max(len(actual), len(ideal)), 3)


def escalation_outcomes(tool_history: List[Dict[str, Any]],
                        confidence_scores: Dict[str, float],
                        threshold: Optional[float] = None) -> Dict[str, int]:
    """Count sub-questions whose first tool was weak, and how many the cascade recovered."""
    threshold = settings.confidence_threshold if threshold is None else threshold
    first_score: Dict[str, float] = {}
    for entry in tool_history:
        sq = entry.get("sub_question_id")
        if entry.get("attempt") == 1 and sq not in first_score and "llm_confidence" in entry:
            first_score[sq] = float(entry["llm_confidence"])
    weak = [sq for sq, s in first_score.items() if s < threshold]
    caught = [sq for sq in weak if confidence_scores.get(sq, 0.0) >= threshold]
    return {"weak_first_tool": len(weak), "recovered": len(caught), "sub_questions": len(first_score)}


def rate(numerator: int, denominator: int) -> Optional[float]:
    return round(numerator / denominator, 3) if denominator else None


class _Verdict(BaseModel):
    verdict: Literal["correct", "partial", "incorrect"] = Field(
        ..., description="correct = all key facts right; partial = some right, none contradicted; incorrect otherwise"
    )
    reason: str = ""


VERDICT_SCORES = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}

# ── Clarification requests: scoring rule fixed before held-out v3 was opened ──
# (backend/eval/ANALYSIS.md, "Scoring rule for clarification requests"). An answer that asks which
# company is meant is correct only if the reference marks the question ambiguous; otherwise it is
# wrong. Decided by rule, not by the judge, so it is applied the same way in every run.
# A request to the user — not a statement such as "the evidence does not identify which company"
_CLARIFICATION = re.compile(
    r"which company (?:do you mean|are you (?:referring to|asking about)|is meant)\s*\?"
    r"|please (?:specify|clarify|name|provide|tell me|indicate|ask again with)\b[^.?!]{0,40}\bcompan"
    r"|(?:could|can|would) you (?:please )?(?:specify|clarify|name|tell me|indicate)\b[^.?!]{0,40}\bcompan",
    re.IGNORECASE,
)
_AMBIGUOUS_REFERENCE = re.compile(r"\bambiguous\b|\bclarif|which company is meant|\bask(?:s|ing)? which\b",
                                  re.IGNORECASE)
CLARIFICATION_MAX_WORDS = 80      # a clarification request asks; it does not also give an answer


def is_clarification_request(answer: str) -> bool:
    """The answer asks which company is meant instead of answering."""
    return bool(_CLARIFICATION.search(answer or "")) and len((answer or "").split()) <= CLARIFICATION_MAX_WORDS


def reference_marks_ambiguous(reference: str) -> bool:
    """The reference answer itself says the question is ambiguous (or that the right answer is to ask)."""
    return bool(_AMBIGUOUS_REFERENCE.search(reference or ""))


def clarification_verdict(expected: str, answer: str) -> Optional[Dict[str, Any]]:
    """The rule's verdict for a clarification request; None for any other answer (the judge decides)."""
    if not is_clarification_request(answer):
        return None
    ambiguous = reference_marks_ambiguous(expected)
    return {
        "verdict": "correct" if ambiguous else "incorrect",
        "score": 1.0 if ambiguous else 0.0,
        "reason": ("clarification request on a question its reference marks ambiguous" if ambiguous
                   else "clarification request on a question that is not ambiguous"),
        "judged_by": "clarification rule",
    }

_JUDGE_SYSTEM = (
    "You grade answers to questions about SEC filings against a reference answer. "
    "Judge only factual agreement with the reference; ignore style and extra correct detail. "
    "Respond with valid JSON only."
)


async def answer_correctness(question: str, expected: str, answer: str) -> Dict[str, Any]:
    """LLM-judged correctness vs. the expected answer: {'verdict', 'score', 'reason'}."""
    if not answer.strip():
        return {"verdict": "incorrect", "score": 0.0, "reason": "empty answer"}
    ruled = clarification_verdict(expected, answer)
    if ruled is not None:
        return ruled
    prompt = (
        f"Question: {question}\n\nReference answer: {expected}\n\nCandidate answer: {answer[:2500]}\n\n"
        "Is the candidate answer factually consistent with the reference answer?\n"
        '- "correct": it states the reference\'s key facts (names, figures, yes/no) correctly\n'
        '- "partial": some key facts are right and none contradict the reference\n'
        '- "incorrect": key facts are missing, wrong, or it says it cannot answer\n'
        'Return JSON: {"verdict": "<correct | partial | incorrect>", "reason": "<one short sentence>"}'
    )
    try:
        result = await get_judge_provider().generate_structured(
            prompt=prompt, output_model=_Verdict, system_prompt=_JUDGE_SYSTEM,
            temperature=0.0, max_tokens=150,
        )
        return {"verdict": result.verdict, "score": VERDICT_SCORES[result.verdict], "reason": result.reason}
    except Exception as e:  # judge failure is recorded, not fatal
        return {"verdict": "error", "score": None, "reason": f"judge failed: {e}"}

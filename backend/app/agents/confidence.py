"""
Confidence scoring — self-critique after every tool call.

Phase 2 upgrade: richer schema with `answers_question` and
`has_required_entities` fields that give the escalation logic
actionable signal beyond a single float.

The scorer sends only the top 3-4 chunk snippets to the LLM
(not all 12) to stay inside the 3072-token context budget.

Research Contribution #2: the confidence score drives the
escalation cascade that is the core of the agentic design.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from app.config.settings import settings
from app.llm.provider import get_llm_provider
from app.models.retrieval import ConfidenceScore, SubQuestion, ToolResult
from app.utils.logging import get_logger

logger = get_logger(__name__)

# Maximum number of evidence chunks to send to the confidence scorer.
# Keeping this low saves ~1000 tokens vs sending all 12 chunks.
_MAX_SCORER_CHUNKS = 4
# Character budget per chunk snippet sent to the scorer
_CHUNK_CHAR_BUDGET = 600


# ── Extended internal scoring model (not yet exposed in retrieval.py) ─────────

Rating = Literal["irrelevant", "mentions_topic", "general", "partial", "substantial", "complete"]

# The scorer picks a rubric band, not a number: asked for a float, the local
# model anchored on whatever number the prompt showed (it returned the example's
# 0.65 for almost every sub-question). Each band maps to a score inside the
# rubric's range, so the 0.70 threshold still means "substantially answers".
RATING_SCORES: Dict[str, float] = {
    "irrelevant": 0.10,
    "mentions_topic": 0.28,
    "general": 0.45,
    "partial": 0.62,
    "substantial": 0.78,
    "complete": 0.92,
}


class _ConfidenceScoreV2(BaseModel):
    """Phase 2 extended confidence schema.

    The model returns a categorical `rating`; score_confidence maps it to a
    float for the existing ConfidenceScore (score, justification,
    suggested_tool). Diagnostic fields (answers_question,
    has_required_entities, missing) drive the escalation logic.
    """
    rating: Rating = Field(
        ...,
        description="Rubric band: irrelevant | mentions_topic | general | partial | substantial | complete",
    )
    justification: str = Field(
        ...,
        description="One-sentence reason for the score"
    )
    answers_question: bool = Field(
        default=True,
        description="True if the evidence actually addresses the question topic"
    )
    has_required_entities: bool = Field(
        default=True,
        description="True if named entities required by the question appear in the evidence (e.g. supplier names, company names)"
    )
    missing: List[str] = Field(
        default_factory=list,
        description="Key facts that are missing from the evidence (max 3 items)"
    )
    suggested_tool: Optional[str] = Field(
        default=None,
        description="If a different tool would clearly do better: 'vector', 'graph', or 'vision'"
    )


_CONFIDENCE_SYSTEM_PROMPT = (
    "You are a strict evidence quality assessor for a financial research system. "
    "Your job is to judge whether retrieved evidence ACTUALLY answers the sub-question. "
    "Rate the evidence with exactly one of these ratings:\n"
    "  irrelevant: Evidence is completely irrelevant, empty, or about a different company/topic entirely.\n"
    "  mentions_topic: Evidence mentions the company/topic but contains ZERO specific information about what was asked.\n"
    "  general: Evidence addresses the general topic but is missing the SPECIFIC details asked "
    "(e.g., no named suppliers, no percentages, no specific risk descriptions).\n"
    "  partial: Evidence partially answers with some specific details, but important information is absent or incomplete.\n"
    "  substantial: Evidence substantially answers the question with specific details — "
    "named entities, figures, or described mechanisms.\n"
    "  complete: Evidence completely and specifically answers the question with all relevant details.\n\n"
    "For 'has_required_entities': set false if the question asks for specific named entities "
    "(supplier names, company names, person names, products) but the evidence contains only "
    "generic descriptions without those names.\n"
    "For 'missing': list up to 3 specific facts that would make the answer complete.\n"
    "KEY RULE: Ask yourself — 'Would a researcher, reading only this evidence, have a SPECIFIC "
    "answer to the question?' If the answer contains actual named entities (e.g., 'TSMC', 'SK Hynix'), "
    "specific percentages, dates, or described mechanisms, rate it 'substantial' or 'complete'. "
    "If the evidence only says the company mentioned the topic in general, rate it 'general' or lower. "
    "There is no neutral default rating — decide from the evidence. "
    "You MUST respond with valid JSON matching the requested schema."
)


def _trim_evidence_for_scorer(content: str) -> str:
    """Extract top N chunk snippets from vector search content.

    Sends only the first _MAX_SCORER_CHUNKS chunks, each trimmed to
    _CHUNK_CHAR_BUDGET characters, so the confidence prompt fits within
    the 3072-token context budget.
    """
    import re

    # Match chunk blocks: [N] (similarity=X.XX) DOC | Section | pages M-N\n    text
    chunk_pattern = re.compile(
        r'\[(\d+)\]\s*\(similarity=[\d.]+\)\s*\S+\s*\|\s*[^|]+\s*\|\s*pages?\s*\d+-\d+\s*\n(.*?)(?=\n\s*\[\d+\]|\Z)',
        re.DOTALL,
    )

    matches = list(chunk_pattern.finditer(content))
    if not matches:
        # Not in structured format — just trim the raw content
        return content[:_MAX_SCORER_CHUNKS * _CHUNK_CHAR_BUDGET]

    snippets = []
    for m in matches[:_MAX_SCORER_CHUNKS]:
        # Keep header line + first _CHUNK_CHAR_BUDGET chars of text
        header_end = m.start(2)
        header = content[m.start():header_end].strip()
        text = m.group(2).strip()[:_CHUNK_CHAR_BUDGET]
        snippets.append(f"{header}\n{text}")

    return "\n\n".join(snippets)


def _build_confidence_prompt(
    sub_question: SubQuestion,
    tool_result: ToolResult,
) -> str:
    """Build the prompt for Phase 2 LLM-based confidence scoring."""
    # Only send top chunks, not the full content
    evidence_preview = _trim_evidence_for_scorer(tool_result.content)

    return f"""Evaluate whether the following evidence answers the sub-question.

Sub-question: {sub_question.question}
Tool used: {tool_result.tool_name.value}
Source count: {len(tool_result.source_refs)} (showing top {_MAX_SCORER_CHUNKS})
Tool raw confidence: {tool_result.raw_confidence:.2f}

Evidence (trimmed to top chunks):
---
{evidence_preview}
---

Evaluate:
1. Does the evidence actually ADDRESS the sub-question topic? (answers_question: true/false)
2. Does the evidence contain the NAMED ENTITIES the question needs?
   e.g., if the question asks "which suppliers does NVIDIA use?", does the evidence name
   specific suppliers like TSMC, Samsung, SK Hynix? (has_required_entities: true/false)
3. Pick ONE rating from the rubric (see system prompt).
4. One-sentence justification — MUST mention the actual question topic above, NOT the example below.
5. List up to 3 missing facts (empty list if evidence is sufficient).
6. If the rating is below 'substantial' and a DIFFERENT tool would clearly work better, suggest it:
   - "graph" for entity lookups (CEO, board, suppliers, competitors)
   - "vector" for narrative text (risk factors, strategies, descriptions)
   - "vision" only for explicit chart/figure questions

Respond with ONLY valid JSON:
```json
{{
  "rating": "<one of: irrelevant | mentions_topic | general | partial | substantial | complete>",
  "justification": "<write ONE sentence about the evidence quality for the SPECIFIC question above — do NOT copy this placeholder>",
  "answers_question": <true or false>,
  "has_required_entities": <true or false>,
  "missing": ["<specific missing fact>"],
  "suggested_tool": <"vector", "graph", "vision" or null>
}}
```
The justification MUST reference the actual topic of the sub-question: '{sub_question.question[:80]}'"""


async def score_confidence(
    sub_question: SubQuestion,
    tool_result: ToolResult,
) -> ConfidenceScore:
    """Score how well a tool result answers its sub-question.

    Phase 2: Uses the richer _ConfidenceScoreV2 schema internally,
    then converts to the existing ConfidenceScore for backward compat.
    Logs the extended fields for diagnostics.

    Args:
        sub_question: The sub-question that was asked
        tool_result: The tool's returned evidence

    Returns:
        ConfidenceScore with score, justification, and optional tool suggestion
    """
    # Fast path: empty/error results get minimum score without LLM call
    if (
        not tool_result.content
        or tool_result.content.startswith("No results found")
        or tool_result.content.startswith("No visual assets")
        or tool_result.content.startswith("Vision")
        or tool_result.raw_confidence == 0.0
    ):
        logger.info(
            "confidence_fast_path",
            sq_id=sub_question.id,
            reason="empty_or_no_results",
            raw_confidence=tool_result.raw_confidence,
        )
        suggested = _heuristic_tool_suggestion(sub_question, tool_result)
        return ConfidenceScore(
            score=max(tool_result.raw_confidence, 0.1),
            justification="No results returned from the tool -- evidence is empty or not found.",
            suggested_tool=suggested,
        )

    llm = get_llm_provider()
    prompt = _build_confidence_prompt(sub_question, tool_result)

    try:
        result = await llm.generate_structured(
            prompt=prompt,
            output_model=_ConfidenceScoreV2,
            system_prompt=_CONFIDENCE_SYSTEM_PROMPT,
            temperature=0.0,
            max_tokens=300,
        )

        # Guard against template-leak: the model (at temperature 0) may echo the
        # static example justification instead of writing one specific to the question.
        # Detect by checking that at least one word from the question appears in the
        # justification; if not, replace with a safe auto-generated fallback.
        q_words = {w for w in sub_question.question.lower().split() if len(w) > 3}
        j_words = set(result.justification.lower().split())
        if q_words and not (q_words & j_words):
            logger.warning(
                "confidence_justification_suspected_leak",
                sq_id=sub_question.id,
                justification=result.justification[:120],
            )
            detail = "sufficient" if result.has_required_entities else "insufficient"
            stance = "addresses" if result.answers_question else "does not address"
            result.justification = (
                f"Evidence {stance} the question with {detail} specific detail."
            )

        # Rubric band → score (the schema only admits the six ratings)
        clamped_score = RATING_SCORES[result.rating]

        # Validate suggested_tool
        valid_tools = {"vector", "graph", "vision"}
        suggested = result.suggested_tool
        if suggested and suggested not in valid_tools:
            suggested = None

        # Phase 2: if has_required_entities=False, push score down slightly
        # so that the escalation cascade is more likely to try the graph tool.
        # IMPORTANT: Only apply for entity-SEEKING questions, not narrative/disclosure questions.
        # "What risk factors..." and "What does the 10-K disclose..." are narrative — entities are nice
        # to have but not required. "Who supplies NVIDIA?" or "Name NVIDIA's foundries" are entity-seeking.
        adjusted_score = clamped_score
        if not result.has_required_entities:
            q_lower = sub_question.question.lower()

            # Narrative/disclosure patterns — entity adjustment should NOT apply
            narrative_patterns = (
                "risk factor", "disclose", "disclosure", "describe", "discuss",
                "what does", "what are the", "what risk", "what challenges",
                "how does", "explain", "outline", "summarize",
                "concentration", "dependence",
            )
            is_narrative = any(p in q_lower for p in narrative_patterns)

            # Entity-seeking patterns — adjustment SHOULD apply
            entity_seeking_patterns = (
                "who is", "who are", "name the", "list the", "which compan",
                "who supplies", "who manufactur", "identify the",
            )
            is_entity_seeking = any(p in q_lower for p in entity_seeking_patterns)

            if is_entity_seeking and not is_narrative:
                # Cap at threshold - 0.01 to trigger escalation
                adjusted_score = min(clamped_score, settings.confidence_threshold - 0.01)
                if adjusted_score < clamped_score:
                    suggested = suggested or "graph"
                    logger.info(
                        "confidence_adjusted_missing_entities",
                        sq_id=sub_question.id,
                        original_score=clamped_score,
                        adjusted_score=adjusted_score,
                        missing=result.missing,
                    )
            elif not is_narrative:
                # Generic entity keywords — only log, don't adjust
                logger.info(
                    "confidence_entities_missing_but_narrative",
                    sq_id=sub_question.id,
                    score=clamped_score,
                    missing=result.missing,
                )

        # Log extended diagnostics
        logger.info(
            "confidence_scored",
            sq_id=sub_question.id,
            tool=tool_result.tool_name.value,
            raw_confidence=tool_result.raw_confidence,
            rating=result.rating,
            llm_score=adjusted_score,
            justification=result.justification[:100],
            answers_question=result.answers_question,
            has_required_entities=result.has_required_entities,
            missing=result.missing,
            suggested_tool=suggested,
        )

        return ConfidenceScore(
            score=adjusted_score,
            justification=result.justification,
            suggested_tool=suggested,
            missing=result.missing,
        )

    except Exception as e:
        # On LLM failure, fall back to the tool's raw confidence
        logger.warning(
            "confidence_scoring_failed",
            sq_id=sub_question.id,
            error=str(e),
            fallback_to="raw_confidence",
        )
        return ConfidenceScore(
            score=tool_result.raw_confidence,
            justification=f"Confidence scoring failed ({e}), using tool raw confidence.",
            suggested_tool=None,
        )


def _heuristic_tool_suggestion(
    sub_question: SubQuestion,
    tool_result: ToolResult,
) -> str | None:
    """Quick heuristic to suggest an alternate tool when results are empty."""
    q = sub_question.question.lower()
    current = tool_result.tool_name.value

    if current == "graph":
        return "vector"

    if current == "vector":
        entity_keywords = ("who is", "ceo", "board member", "competitor", "supplier", "acquired")
        if any(kw in q for kw in entity_keywords):
            return "graph"
        return None

    if current == "vision":
        return "vector"

    return None

"""
Unit tests for Phase 2: Confidence scoring improvements.

Tests:
1. _trim_evidence_for_scorer extracts top N chunks and respects budget
2. Entity-missing score adjustment for entity-seeking questions
3. Score clamped within [0, 1]
4. Heuristic tool suggestion logic
5. Extended confidence fields logged correctly
"""

import pytest

from app.agents.confidence import (
    _trim_evidence_for_scorer,
    _heuristic_tool_suggestion,
    _MAX_SCORER_CHUNKS,
    _CHUNK_CHAR_BUDGET,
)
from app.models.retrieval import SourceReference, ToolName, ToolResult, SubQuestion


# ── Helpers ──────────────────────────────────────────────────────────────────

def _make_chunk_content(n: int = 6) -> str:
    """Build a mock vector search content string with n chunks."""
    chunks = []
    for i in range(n):
        chunks.append(
            f"  [{i+1}] (similarity={0.70 - i*0.01:.2f}) "
            f"DOC-NVDA-10-K-2025 | Item 1A Risk Factors | pages 25-66\n"
            f"      " + ("x" * 800)  # 800-char text per chunk
        )
    return f"Found {n} relevant chunk(s):\n\n" + "\n\n".join(chunks)


def _make_tool_result(content: str = "", confidence: float = 0.68) -> ToolResult:
    return ToolResult(
        content=content or "Found 1 relevant chunk(s):\n  [1] (similarity=0.70) DOC | Sec | pages 1-10\n      text",
        source_refs=[],
        raw_confidence=confidence,
        latency_ms=500.0,
        tool_name=ToolName.VECTOR_SEARCH,
    )


def _make_sub_question(question: str = "What are the risks?") -> SubQuestion:
    return SubQuestion(question=question, preferred_tool=ToolName.VECTOR_SEARCH)


# ── Tests: _trim_evidence_for_scorer ─────────────────────────────────────────

class TestTrimEvidenceForScorer:

    def test_limits_to_max_scorer_chunks(self):
        content = _make_chunk_content(n=10)
        trimmed = _trim_evidence_for_scorer(content)
        # Should contain at most _MAX_SCORER_CHUNKS chunk headers
        import re
        matches = re.findall(r'\[\d+\]\s*\(similarity=', trimmed)
        assert len(matches) <= _MAX_SCORER_CHUNKS

    def test_trims_chunk_text_to_budget(self):
        content = _make_chunk_content(n=2)
        trimmed = _trim_evidence_for_scorer(content)
        # Each chunk text should not exceed budget
        lines = trimmed.split("\n")
        for i, line in enumerate(lines):
            if line.strip().startswith("x"):
                assert len(line.strip()) <= _CHUNK_CHAR_BUDGET + 10  # allow header

    def test_handles_empty_content(self):
        result = _trim_evidence_for_scorer("")
        assert result == ""

    def test_handles_non_structured_content(self):
        content = "Some plain text without chunk format " * 100
        result = _trim_evidence_for_scorer(content)
        assert len(result) <= _MAX_SCORER_CHUNKS * _CHUNK_CHAR_BUDGET

    def test_preserves_chunk_headers(self):
        content = _make_chunk_content(n=3)
        trimmed = _trim_evidence_for_scorer(content)
        assert "DOC-NVDA-10-K-2025" in trimmed
        assert "Item 1A Risk Factors" in trimmed


# ── Tests: _heuristic_tool_suggestion ────────────────────────────────────────

class TestHeuristicToolSuggestion:

    def test_graph_suggests_vector(self):
        sq = _make_sub_question("What risk factors are disclosed?")
        tr = ToolResult(
            content="", source_refs=[], raw_confidence=0.1,
            latency_ms=0, tool_name=ToolName.GRAPH_QUERY,
        )
        assert _heuristic_tool_suggestion(sq, tr) == "vector"

    def test_vector_with_entity_question_suggests_graph(self):
        sq = _make_sub_question("Who is the CEO of NVIDIA?")
        tr = _make_tool_result()
        assert _heuristic_tool_suggestion(sq, tr) == "graph"

    def test_vector_supplier_question_suggests_graph(self):
        sq = _make_sub_question("What supplier concentration risks does NVIDIA disclose?")
        tr = _make_tool_result()
        assert _heuristic_tool_suggestion(sq, tr) == "graph"

    def test_vector_narrative_question_suggests_none(self):
        sq = _make_sub_question("What does NVIDIA say about AI market trends?")
        tr = _make_tool_result()
        assert _heuristic_tool_suggestion(sq, tr) is None

    def test_vision_suggests_vector(self):
        sq = _make_sub_question("What does this chart show?")
        tr = ToolResult(
            content="", source_refs=[], raw_confidence=0.1,
            latency_ms=0, tool_name=ToolName.VISION_ANALYSIS,
        )
        assert _heuristic_tool_suggestion(sq, tr) == "vector"


# ── Tests: SubQuestion model ──────────────────────────────────────────────────

class TestSubQuestionModel:

    def test_defaults(self):
        sq = SubQuestion(question="Test?")
        assert sq.preferred_tool == ToolName.VECTOR_SEARCH
        assert sq.dependencies == []
        assert sq.status == "pending"

    def test_id_is_prefixed(self):
        sq = SubQuestion(question="Test?")
        assert sq.id.startswith("SQ-")


# ── Categorical rating (fixes the copied-0.65 score leak) ────────────────────

import re

from app.agents import confidence as confidence_mod
from app.agents.confidence import RATING_SCORES, _build_confidence_prompt, score_confidence


class _FakeLLM:
    def __init__(self, payload=None, error=None):
        self.payload, self.error = payload, error

    async def generate_structured(self, prompt, output_model, **kwargs):
        if self.error:
            raise self.error
        return output_model.model_validate(self.payload)


def _payload(rating, **extra):
    base = {
        "rating": rating,
        "justification": "The evidence names the risks the question asks about.",
        "answers_question": True,
        "has_required_entities": True,
        "missing": [],
        "suggested_tool": None,
    }
    base.update(extra)
    return base


class TestCategoricalRating:
    def test_ratings_map_into_rubric_bands_around_threshold(self):
        assert RATING_SCORES["partial"] < 0.70 <= RATING_SCORES["substantial"]
        assert sorted(RATING_SCORES.values()) == list(RATING_SCORES.values())

    def test_prompt_example_has_no_numeric_score(self):
        prompt = _build_confidence_prompt(_make_sub_question(), _make_tool_result())
        example = prompt[prompt.index("```json"):]
        assert not re.search(r"\d\.\d", example), "a numeric example score invites the model to copy it"
        assert '"score"' not in example

    @pytest.mark.parametrize("rating", list(RATING_SCORES))
    async def test_rating_becomes_score(self, monkeypatch, rating):
        monkeypatch.setattr(confidence_mod, "get_llm_provider", lambda: _FakeLLM(_payload(rating)))
        sq = _make_sub_question("What risk factors does NVIDIA disclose?")
        result = await score_confidence(sq, _make_tool_result())
        assert result.score == RATING_SCORES[rating]

    async def test_invalid_rating_falls_back_to_raw_confidence(self, monkeypatch):
        monkeypatch.setattr(
            confidence_mod, "get_llm_provider",
            lambda: _FakeLLM(_payload("<one of: irrelevant | complete>")),
        )
        result = await score_confidence(_make_sub_question(), _make_tool_result(confidence=0.68))
        assert result.score == 0.68

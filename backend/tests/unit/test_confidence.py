"""
Unit tests for Phase 5 — confidence scoring and escalation cascade.

Tests the pure-Python parts: model serialization, cascade logic,
tool override routing, and JSONL log writing. No LLM calls needed.
"""

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from app.agents.escalation import DEFAULT_CASCADE, get_next_tool, log_escalation_event
from app.models.retrieval import (
    ConfidenceScore,
    EscalationEvent,
    ToolName,
    ToolResult,
)


# ── ConfidenceScore model ───────────────────────────────────────────────────


class TestConfidenceScoreModel:
    def test_valid_score(self):
        cs = ConfidenceScore(
            score=0.85,
            justification="Evidence directly answers the question with specific details.",
        )
        assert cs.score == 0.85
        assert cs.suggested_tool is None

    def test_with_suggested_tool(self):
        cs = ConfidenceScore(
            score=0.35,
            justification="Evidence is irrelevant text.",
            suggested_tool="graph",
        )
        assert cs.suggested_tool == "graph"

    def test_score_clamped_low(self):
        with pytest.raises(Exception):
            ConfidenceScore(score=-0.1, justification="bad")

    def test_score_clamped_high(self):
        with pytest.raises(Exception):
            ConfidenceScore(score=1.5, justification="bad")

    def test_serialization_roundtrip(self):
        cs = ConfidenceScore(
            score=0.72,
            justification="Good evidence.",
            suggested_tool="vector",
        )
        dumped = cs.model_dump()
        restored = ConfidenceScore.model_validate(dumped)
        assert restored.score == 0.72
        assert restored.suggested_tool == "vector"


# ── EscalationEvent model ──────────────────────────────────────────────────


class TestEscalationEventModel:
    def test_creation(self):
        event = EscalationEvent(
            sub_question_id="SQ-abc123",
            from_tool="vector",
            to_tool="graph",
            old_confidence=0.42,
            reason="Insufficient relationship evidence",
        )
        assert event.event == "tool_escalation"
        assert event.from_tool == "vector"
        assert event.to_tool == "graph"
        assert event.old_confidence == 0.42
        assert event.new_confidence == 0.0  # default
        assert event.timestamp  # auto-generated

    def test_serialization_matches_section2_schema(self):
        """Verify the serialized shape matches the Section 2 schema from the master prompt."""
        event = EscalationEvent(
            sub_question_id="sq3",
            from_tool="vector",
            to_tool="graph",
            old_confidence=0.42,
            new_confidence=0.87,
            reason="Insufficient relationship evidence",
        )
        dumped = event.model_dump()
        assert dumped["event"] == "tool_escalation"
        assert "sub_question_id" in dumped
        assert "from_tool" in dumped
        assert "to_tool" in dumped
        assert "old_confidence" in dumped
        assert "new_confidence" in dumped
        assert "reason" in dumped
        assert "timestamp" in dumped

    def test_json_serialization(self):
        event = EscalationEvent(
            sub_question_id="SQ-test",
            from_tool="graph",
            to_tool="vector",
            old_confidence=0.3,
            reason="Graph returned no results.",
        )
        json_str = json.dumps(event.model_dump())
        parsed = json.loads(json_str)
        assert parsed["from_tool"] == "graph"


# ── get_next_tool cascade logic ─────────────────────────────────────────────


class TestGetNextTool:
    def test_default_cascade_from_vector(self):
        """After vector fails, next should be graph."""
        result = get_next_tool(
            current_tool=ToolName.VECTOR_SEARCH,
            tried_tools=[ToolName.VECTOR_SEARCH],
        )
        assert result == ToolName.GRAPH_QUERY

    def test_default_cascade_from_graph(self):
        """After graph fails (and vector not tried), next should be vector."""
        result = get_next_tool(
            current_tool=ToolName.GRAPH_QUERY,
            tried_tools=[ToolName.GRAPH_QUERY],
        )
        assert result == ToolName.VECTOR_SEARCH

    def test_all_tools_exhausted(self):
        """After all tools tried, should return None."""
        result = get_next_tool(
            current_tool=ToolName.VISION_ANALYSIS,
            tried_tools=[
                ToolName.VECTOR_SEARCH,
                ToolName.GRAPH_QUERY,
                ToolName.VISION_ANALYSIS,
            ],
        )
        assert result is None

    def test_suggested_tool_preferred(self):
        """Suggested tool from confidence scorer should be preferred if untried."""
        result = get_next_tool(
            current_tool=ToolName.VECTOR_SEARCH,
            tried_tools=[ToolName.VECTOR_SEARCH],
            suggested_tool="vision",
        )
        assert result == ToolName.VISION_ANALYSIS

    def test_suggested_tool_ignored_if_already_tried(self):
        """Suggested tool should be ignored if already in tried_tools."""
        result = get_next_tool(
            current_tool=ToolName.GRAPH_QUERY,
            tried_tools=[ToolName.VECTOR_SEARCH, ToolName.GRAPH_QUERY],
            suggested_tool="vector",  # already tried
        )
        # Falls back to cascade: vision is the only untried tool
        assert result == ToolName.VISION_ANALYSIS

    def test_invalid_suggested_tool_ignored(self):
        """Invalid suggested tool name should be ignored."""
        result = get_next_tool(
            current_tool=ToolName.VECTOR_SEARCH,
            tried_tools=[ToolName.VECTOR_SEARCH],
            suggested_tool="invalid_tool_name",
        )
        # Falls back to default cascade: graph
        assert result == ToolName.GRAPH_QUERY

    def test_cascade_order(self):
        """Default cascade should be vector → graph → vision."""
        assert DEFAULT_CASCADE == [
            ToolName.VECTOR_SEARCH,
            ToolName.GRAPH_QUERY,
            ToolName.VISION_ANALYSIS,
        ]


# ── log_escalation_event ────────────────────────────────────────────────────


class TestLogEscalationEvent:
    def test_writes_valid_jsonl(self, tmp_path):
        """Escalation events should be written as valid JSONL."""
        log_file = tmp_path / "test_escalation.jsonl"

        with patch("app.agents.escalation.settings") as mock_settings:
            mock_settings.escalation_log_path = str(log_file)

            event = EscalationEvent(
                sub_question_id="SQ-test1",
                from_tool="vector",
                to_tool="graph",
                old_confidence=0.42,
                reason="Evidence was irrelevant text about financials.",
            )
            log_escalation_event(event)

            event2 = EscalationEvent(
                sub_question_id="SQ-test2",
                from_tool="graph",
                to_tool="vision",
                old_confidence=0.15,
                reason="Graph had no matching relationships.",
            )
            log_escalation_event(event2)

        # Read and validate
        lines = log_file.read_text().strip().split("\n")
        assert len(lines) == 2

        parsed1 = json.loads(lines[0])
        assert parsed1["event"] == "tool_escalation"
        assert parsed1["sub_question_id"] == "SQ-test1"
        assert parsed1["from_tool"] == "vector"
        assert parsed1["to_tool"] == "graph"
        assert parsed1["old_confidence"] == 0.42

        parsed2 = json.loads(lines[1])
        assert parsed2["sub_question_id"] == "SQ-test2"
        assert parsed2["from_tool"] == "graph"

    def test_creates_parent_directory(self, tmp_path):
        """Should create parent directories if they don't exist."""
        log_file = tmp_path / "nested" / "deep" / "escalation.jsonl"

        with patch("app.agents.escalation.settings") as mock_settings:
            mock_settings.escalation_log_path = str(log_file)

            event = EscalationEvent(
                sub_question_id="SQ-dir-test",
                from_tool="vector",
                to_tool="graph",
                old_confidence=0.5,
                reason="Test directory creation.",
            )
            log_escalation_event(event)

        assert log_file.exists()
        assert json.loads(log_file.read_text().strip())["sub_question_id"] == "SQ-dir-test"


# ── Heuristic tool suggestion (confidence.py fast path) ─────────────────────


class TestHeuristicToolSuggestion:
    def test_graph_to_vector_fallback(self):
        """When graph returns nothing, suggest vector."""
        from app.agents.confidence import _heuristic_tool_suggestion
        from app.models.retrieval import SubQuestion

        sq = SubQuestion(question="What risk factors did NVIDIA disclose?")
        tr = ToolResult(
            content="",
            tool_name=ToolName.GRAPH_QUERY,
            raw_confidence=0.1,
        )
        assert _heuristic_tool_suggestion(sq, tr) == "vector"

    def test_vector_to_graph_for_entity_question(self):
        """When vector fails on entity question, suggest graph."""
        from app.agents.confidence import _heuristic_tool_suggestion
        from app.models.retrieval import SubQuestion

        sq = SubQuestion(question="Who is the CEO of NVIDIA?")
        tr = ToolResult(
            content="",
            tool_name=ToolName.VECTOR_SEARCH,
            raw_confidence=0.1,
        )
        assert _heuristic_tool_suggestion(sq, tr) == "graph"

    def test_vector_no_suggestion_for_narrative(self):
        """When vector fails on narrative question, no suggestion (already best tool)."""
        from app.agents.confidence import _heuristic_tool_suggestion
        from app.models.retrieval import SubQuestion

        sq = SubQuestion(question="What strategy does AMD report for data center growth?")
        tr = ToolResult(
            content="",
            tool_name=ToolName.VECTOR_SEARCH,
            raw_confidence=0.1,
        )
        assert _heuristic_tool_suggestion(sq, tr) is None


class TestVisionAvailability:
    """Vision is skipped when the corpus has no chart assets to analyse."""

    def test_default_cascade_skips_vision(self):
        nxt = get_next_tool(
            current_tool=ToolName.GRAPH_QUERY,
            tried_tools=[ToolName.VECTOR_SEARCH, ToolName.GRAPH_QUERY],
            vision_available=False,
        )
        assert nxt is None

    def test_suggested_vision_ignored(self):
        nxt = get_next_tool(
            current_tool=ToolName.VECTOR_SEARCH,
            tried_tools=[ToolName.VECTOR_SEARCH],
            suggested_tool="vision",
            vision_available=False,
        )
        assert nxt == ToolName.GRAPH_QUERY

    def test_vision_still_used_when_assets_exist(self):
        nxt = get_next_tool(
            current_tool=ToolName.GRAPH_QUERY,
            tried_tools=[ToolName.VECTOR_SEARCH, ToolName.GRAPH_QUERY],
            vision_available=True,
        )
        assert nxt == ToolName.VISION_ANALYSIS

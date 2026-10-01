"""Unit tests for the Phase 7 evaluation harness logic.

Tests the retrieval recall computation, tool utilization metrics, and
aggregate statistics — without requiring Neo4j or Ollama to be running.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

# Import eval script helpers via path manipulation
import importlib.util

_EVAL_SCRIPT = Path(__file__).resolve().parent.parent.parent.parent / "scripts" / "run_eval.py"


def _load_eval_module():
    """Dynamically load run_eval.py without executing __main__."""
    spec = importlib.util.spec_from_file_location("run_eval", str(_EVAL_SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Load once at module level
try:
    _eval = _load_eval_module()
    _compute_retrieval_recall = _eval._compute_retrieval_recall
    _compute_tool_utilization = _eval._compute_tool_utilization
    _aggregate_results = _eval._aggregate_results
    _EVAL_AVAILABLE = True
except Exception:
    _EVAL_AVAILABLE = False


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _make_state(
    content: str = "",
    final_answer: str = "",
    tool_history: List[Dict[str, Any]] = None,
    escalation_events: List[Dict[str, Any]] = None,
    status: str = "done",
    claims: List[Dict[str, Any]] = None,
):
    """Build a minimal fake AgentState-like object."""
    from app.models.retrieval import AgentState, ToolResult, ToolName

    state = AgentState(user_question="test")
    state.final_answer = final_answer
    state.status = status
    state.claims = claims or []
    state.tool_history = tool_history or []
    state.escalation_events = escalation_events or []

    if content:
        tr = ToolResult(
            content=content,
            tool_name=ToolName.VECTOR_SEARCH,
            raw_confidence=0.7,
        )
        state.evidence = [tr]
    else:
        state.evidence = []

    return state


# ── Tests: Retrieval Recall ───────────────────────────────────────────────────

@pytest.mark.skipif(not _EVAL_AVAILABLE, reason="run_eval.py not loadable")
class TestRetrievalRecall:

    def test_full_recall_when_all_found(self):
        state = _make_state(
            content="NVIDIA faces supply chain risks from TSMC and other foundries.",
            final_answer="NVIDIA identifies TSMC and Samsung as key suppliers.",
        )
        result = _compute_retrieval_recall(
            state,
            expected_topics=["supply chain", "foundries"],  # match exact word in content
            expected_entities=["NVIDIA", "TSMC"],
        )
        assert result["topic_recall"] == 1.0
        assert result["entity_recall"] == 1.0
        assert result["missing_topics"] == []
        assert result["missing_entities"] == []

    def test_partial_topic_recall(self):
        state = _make_state(
            content="NVIDIA has supply chain risks.",
            final_answer="",
        )
        result = _compute_retrieval_recall(
            state,
            expected_topics=["supply chain", "foundry", "manufacturing"],
            expected_entities=["NVIDIA"],
        )
        assert 0.0 < result["topic_recall"] < 1.0
        assert "supply chain" in result["found_topics"]
        assert "foundry" in result["missing_topics"]
        assert "manufacturing" in result["missing_topics"]

    def test_zero_recall_irrelevant_content(self):
        state = _make_state(
            content="The weather is sunny today.",
            final_answer="",
        )
        result = _compute_retrieval_recall(
            state,
            expected_topics=["supply chain", "concentration"],
            expected_entities=["NVIDIA", "TSMC"],
        )
        assert result["topic_recall"] == 0.0
        assert result["entity_recall"] == 0.0

    def test_case_insensitive_matching(self):
        state = _make_state(
            content="nvidia Corporation faces risks from tsmc taiwan semiconductor.",
            final_answer="",
        )
        result = _compute_retrieval_recall(
            state,
            expected_topics=["concentration"],
            expected_entities=["NVIDIA", "TSMC"],
        )
        # Entity recall should match case-insensitively
        assert "NVIDIA" in result["found_entities"]
        assert "TSMC" in result["found_entities"]

    def test_empty_expected_gives_perfect_recall(self):
        state = _make_state(content="anything", final_answer="")
        result = _compute_retrieval_recall(state, [], [])
        assert result["topic_recall"] == 1.0
        assert result["entity_recall"] == 1.0

    def test_final_answer_is_searched_too(self):
        # Content is empty but answer contains the entity
        state = _make_state(
            content="",
            final_answer="NVIDIA's key supplier is TSMC in Taiwan.",
        )
        result = _compute_retrieval_recall(
            state,
            expected_topics=["taiwan"],
            expected_entities=["TSMC"],
        )
        assert result["entity_recall"] == 1.0
        assert result["topic_recall"] == 1.0


# ── Tests: Tool Utilization ───────────────────────────────────────────────────

@pytest.mark.skipif(not _EVAL_AVAILABLE, reason="run_eval.py not loadable")
class TestToolUtilization:

    def test_pure_vector_utilization(self):
        state = _make_state(tool_history=[
            {"tool": "vector"}, {"tool": "vector"}, {"tool": "vector"},
        ])
        result = _compute_tool_utilization(state)
        assert result["vector_utilization"] == 1.0
        assert result["graph_utilization"] == 0.0
        assert result["total_tool_calls"] == 3

    def test_balanced_tool_utilization(self):
        state = _make_state(tool_history=[
            {"tool": "vector"}, {"tool": "graph"},
        ])
        result = _compute_tool_utilization(state)
        assert result["graph_utilization"] == 0.5
        assert result["vector_utilization"] == 0.5

    def test_escalation_count(self):
        state = _make_state(
            tool_history=[{"tool": "vector"}, {"tool": "graph"}],
            escalation_events=[{"from_tool": "vector", "to_tool": "graph"}],
        )
        result = _compute_tool_utilization(state)
        assert result["escalations"] == 1

    def test_empty_history(self):
        state = _make_state(tool_history=[])
        result = _compute_tool_utilization(state)
        # tool_counts sum is 0, graph_utilization defaults to 0
        assert result["tool_counts"] == {"vector": 0, "graph": 0, "vision": 0, "other": 0}
        assert result["graph_utilization"] == 0.0


# ── Tests: Aggregate Metrics ──────────────────────────────────────────────────

@pytest.mark.skipif(not _EVAL_AVAILABLE, reason="run_eval.py not loadable")
class TestAggregateMetrics:

    def _make_result(
        self,
        query_type="narrative_risk",
        status="done",
        topic_recall=0.8,
        entity_recall=0.6,
        judge_overall=0.75,
        latency=10.0,
        graph_util=0.5,
        claims=2,
        evidence=3,
    ) -> Dict[str, Any]:
        return {
            "query": "test question",
            "query_type": query_type,
            "difficulty": "medium",
            "status": status,
            "error": None,
            "latency_s": latency,
            "answer_length": 500,
            "claims_count": claims,
            "evidence_items": evidence,
            "sub_questions": 2,
            "retrieval": {
                "topic_recall": topic_recall,
                "entity_recall": entity_recall,
                "found_topics": [],
                "missing_topics": [],
                "found_entities": [],
                "missing_entities": [],
            },
            "tool_utilization": {
                "graph_utilization": graph_util,
                "vector_utilization": 1.0 - graph_util,
                "total_tool_calls": 4,
                "escalations": 1,
                "tool_counts": {"graph": 2, "vector": 2},
            },
            "judge": {
                "completeness": judge_overall,
                "accuracy": judge_overall,
                "hallucination_risk": 0.1,
                "overall": judge_overall,
                "justification": "Test",
            },
        }

    def test_success_rate_with_all_successful(self):
        results = [self._make_result() for _ in range(5)]
        agg = _aggregate_results(results)
        assert agg["success_rate"] == 1.0
        assert agg["successful"] == 5
        assert agg["failed"] == 0

    def test_success_rate_with_failures(self):
        results = [self._make_result()] * 3 + [self._make_result(status="error")] * 2
        agg = _aggregate_results(results)
        assert agg["success_rate"] == pytest.approx(0.6, abs=0.01)
        assert agg["successful"] == 3
        assert agg["failed"] == 2

    def test_average_topic_recall(self):
        results = [
            self._make_result(topic_recall=1.0),
            self._make_result(topic_recall=0.5),
            self._make_result(topic_recall=0.75),
        ]
        agg = _aggregate_results(results)
        assert agg["avg_topic_recall"] == pytest.approx(0.75, abs=0.01)

    def test_by_query_type_breakdown(self):
        results = [
            self._make_result(query_type="narrative_risk", topic_recall=0.9),
            self._make_result(query_type="narrative_risk", topic_recall=0.7),
            self._make_result(query_type="entity_seeking", topic_recall=0.5),
        ]
        agg = _aggregate_results(results)
        assert "narrative_risk" in agg["by_query_type"]
        assert "entity_seeking" in agg["by_query_type"]
        assert agg["by_query_type"]["narrative_risk"]["count"] == 2
        assert agg["by_query_type"]["narrative_risk"]["avg_topic_recall"] == pytest.approx(0.8, abs=0.01)
        assert agg["by_query_type"]["entity_seeking"]["count"] == 1

    def test_failed_results_excluded_from_averages(self):
        # Failed result should not pull down the average
        results = [
            self._make_result(topic_recall=1.0),
            self._make_result(status="error", topic_recall=0.0),
        ]
        agg = _aggregate_results(results)
        # Only the successful result is used
        assert agg["avg_topic_recall"] == 1.0

    def test_empty_results(self):
        agg = _aggregate_results([])
        assert agg["total_questions"] == 0
        assert agg["success_rate"] == 0.0
        assert agg["avg_topic_recall"] == 0.0

"""
Unit tests for the escalation cascade inside the orchestrator's execute node.

Drives execute_subquestions_node with scripted tool results and confidence
scores (no LLM, no databases) and checks:
- the live events it emits (tool calls, confidence, escalation, sub-question status),
- that each escalation is logged with the escalated tool's real new_confidence,
- that the final attempt never opens an escalation that can't run,
- that tool failures fall through to the next tool and are surfaced,
- that a sub-question's confidence stays the self-critique score.
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest

from app.agents import orchestrator
from app.agents.events import register_sink, unregister_sink
from app.models.retrieval import (
    ConfidenceScore,
    SourceReference,
    SubQuestion,
    ToolName,
    ToolResult,
)

QUERY_ID = "Q-test-cascade"


def _result(tool: ToolName, raw: float = 0.6) -> ToolResult:
    return ToolResult(
        content=f"evidence from {tool.value}",
        source_refs=[SourceReference(source_type="text_chunk", document_id="DOC-1", chunk_id=f"CH-{tool.value}")],
        raw_confidence=raw,
        latency_ms=5.0,
        tool_name=tool,
    )


def _state(preferred: ToolName = ToolName.VECTOR_SEARCH) -> Dict[str, Any]:
    sq = SubQuestion(id="SQ-1", question="Who supplies NVIDIA?", preferred_tool=preferred)
    return {
        "query_id": QUERY_ID,
        "status": "decomposing",
        "sub_questions": [sq.model_dump()],
        "_schema_text": "",
        "escalation_events": [],
    }


@pytest.fixture
def harness(monkeypatch):
    """Scripted tools + scores, captured events and escalation logs."""
    events: List[Dict[str, Any]] = []
    logged: List[Any] = []
    script: Dict[str, Any] = {"scores": {}, "fail": set(), "suggest": {}, "raw": {}}

    async def fake_route(sub_question, completed_results, schema_text=None, tool_override=None,
                         expand_query=None):
        tool = tool_override or sub_question.preferred_tool
        script.setdefault("expand", []).append(expand_query)
        if tool.value in script["fail"]:
            raise RuntimeError(f"{tool.value} backend down")
        return _result(tool, script["raw"].get(tool.value, 0.6))

    async def fake_score(sub_question, result):
        tool = result.tool_name.value
        return ConfidenceScore(
            score=script["scores"][tool],
            justification=f"{tool} scored",
            suggested_tool=script["suggest"].get(tool),
        )

    monkeypatch.setattr(orchestrator, "route_and_execute", fake_route)
    monkeypatch.setattr(orchestrator, "score_confidence", fake_score)
    monkeypatch.setattr(orchestrator, "log_escalation_event", logged.append)
    monkeypatch.setattr(orchestrator.settings, "skip_llm_confidence", False)
    monkeypatch.setattr(orchestrator.settings, "confidence_threshold", 0.70)
    monkeypatch.setattr(orchestrator.settings, "max_escalations_per_sq", 2)
    # Exercise the full three-tool cascade (the real check looks for chart assets on disk)
    script["vision_available"] = True
    monkeypatch.setattr(orchestrator, "vision_assets_available", lambda: script["vision_available"])
    # Every tool counts as able to answer unless a test says otherwise
    script["graph_relevant"], script["vision_relevant"] = True, True
    monkeypatch.setattr(orchestrator, "graph_can_answer", lambda q, s: script["graph_relevant"])
    monkeypatch.setattr(orchestrator, "is_chart_question", lambda q: script["vision_relevant"])
    register_sink(QUERY_ID, events.append)
    yield script, events, logged
    unregister_sink(QUERY_ID)


def _types(events):
    return [e["type"] for e in events]


class TestEscalationCascade:
    async def test_no_escalation_into_vision_without_chart_assets(self, harness):
        script, events, logged = harness
        script["vision_available"] = False
        script["scores"] = {"vector": 0.20, "graph": 0.30, "vision": 0.10}

        await orchestrator.execute_subquestions_node(_state())

        tool_runs = [e["tool"] for e in events if e["type"] == "tool_call" and e["status"] == "running"]
        # With vision unusable, the last escalation is a filing-language re-search
        assert tool_runs == ["vector", "graph", "vector"]
        assert script["expand"] == [None, None, True]
        assert all(e["to_tool"] != "vision" for e in events if e["type"] == "escalation")

    async def test_text_only_question_re_searches_instead_of_graph_or_vision(self, harness):
        script, events, logged = harness
        script["graph_relevant"], script["vision_relevant"] = False, False
        script["scores"] = {"vector": 0.45}

        await orchestrator.execute_subquestions_node(_state())

        tool_runs = [e["tool"] for e in events if e["type"] == "tool_call" and e["status"] == "running"]
        assert tool_runs == ["vector", "vector"]          # one re-search, no graph, no vision
        assert script["expand"] == [None, True]
        reasons = [e["reason"] for e in events if e["type"] == "escalation"]
        assert len(reasons) == 1 and reasons[0].startswith("Re-searching")

    async def test_re_search_evidence_is_kept_only_if_it_scores_better(self, harness, monkeypatch):
        script, events, logged = harness
        script["graph_relevant"], script["vision_relevant"] = False, False
        calls = []

        async def route(sub_question, completed_results, schema_text=None, tool_override=None, expand_query=None):
            calls.append(expand_query)
            r = _result(ToolName.VECTOR_SEARCH)
            r.content = "re-searched evidence" if expand_query else "first evidence"
            return r

        scores = iter([0.45, 0.45])

        async def score(sub_question, result):
            return ConfidenceScore(score=next(scores), justification="partial")

        monkeypatch.setattr(orchestrator, "route_and_execute", route)
        monkeypatch.setattr(orchestrator, "score_confidence", score)
        state = await orchestrator.execute_subquestions_node(_state())
        assert calls == [None, True]
        assert "re-searched evidence" not in state["evidence"][0]["content"]

    async def test_no_re_search_when_the_first_search_already_expanded(self, harness, monkeypatch):
        script, events, logged = harness
        script["graph_relevant"], script["vision_relevant"] = False, False
        script["scores"] = {"vector": 0.45}
        expanded = _result(ToolName.VECTOR_SEARCH)
        expanded.metadata["query_expanded"] = True

        async def route(sub_question, completed_results, schema_text=None, tool_override=None, expand_query=None):
            return expanded

        monkeypatch.setattr(orchestrator, "route_and_execute", route)
        await orchestrator.execute_subquestions_node(_state())
        assert [e for e in events if e["type"] == "escalation"] == []

    async def test_scorer_suggestion_of_an_irrelevant_tool_is_ignored(self, harness):
        script, events, logged = harness
        script["graph_relevant"] = False
        script["vision_relevant"] = True
        script["scores"] = {"vector": 0.30, "vision": 0.80}
        script["suggest"] = {"vector": "graph"}

        await orchestrator.execute_subquestions_node(_state())

        tool_runs = [e["tool"] for e in events if e["type"] == "tool_call" and e["status"] == "running"]
        assert tool_runs == ["vector", "vision"]

    async def test_low_vector_escalates_to_graph_and_logs_new_confidence(self, harness):
        script, events, logged = harness
        script["scores"] = {"vector": 0.40, "graph": 0.90}
        script["suggest"] = {"vector": "graph"}

        state = await orchestrator.execute_subquestions_node(_state())

        escalations = [e for e in events if e["type"] == "escalation"]
        assert len(escalations) == 1
        assert escalations[0]["from_tool"] == "vector"
        assert escalations[0]["to_tool"] == "graph"
        assert escalations[0]["old_confidence"] == 0.40
        assert escalations[0]["query_id"] == QUERY_ID

        # Logged once, after the graph result was scored
        assert len(logged) == 1
        assert logged[0].new_confidence == 0.90
        assert state["escalation_events"][0]["new_confidence"] == 0.90

        final = [e for e in events if e["type"] == "sub_question_status"][-1]
        assert final["status"] == "completed"
        assert final["confidence"] == 0.90
        assert final["state"] == "verified"
        assert state["confidence_scores"]["SQ-1"] == 0.90

    async def test_event_order_for_one_attempt(self, harness):
        script, events, _ = harness
        script["scores"] = {"vector": 0.85}
        await orchestrator.execute_subquestions_node(_state())
        assert _types(events) == [
            "status",               # executing
            "sub_question_status",  # running
            "tool_call",            # running
            "tool_call",            # done
            "confidence",
            "sub_question_status",  # completed
        ]
        done = events[3]
        assert done["status"] == "done" and done["source_count"] == 1
        assert events[4]["state"] == "verified"

    async def test_exhausted_cascade_never_escalates_past_last_attempt(self, harness):
        script, events, logged = harness
        script["scores"] = {"vector": 0.20, "graph": 0.30, "vision": 0.10}

        state = await orchestrator.execute_subquestions_node(_state())

        tool_runs = [e["tool"] for e in events if e["type"] == "tool_call" and e["status"] == "running"]
        assert tool_runs == ["vector", "graph", "vision"]
        # Two escalations, each resolved by the next tool's score — none left dangling
        assert [(e.from_tool, e.to_tool, e.new_confidence) for e in logged] == [
            ("vector", "graph", 0.30),
            ("graph", "vision", 0.10),
        ]
        assert len([e for e in events if e["type"] == "escalation"]) == 2
        # Best attempt wins; the state reflects its self-critique score
        assert state["confidence_scores"]["SQ-1"] == 0.30
        final = [e for e in events if e["type"] == "sub_question_status"][-1]
        assert final["state"] == "flagged"

    async def test_max_escalations_zero_means_single_attempt(self, harness, monkeypatch):
        script, events, logged = harness
        monkeypatch.setattr(orchestrator.settings, "max_escalations_per_sq", 0)
        script["scores"] = {"vector": 0.20}
        await orchestrator.execute_subquestions_node(_state())
        assert not [e for e in events if e["type"] == "escalation"]
        assert logged == []

    async def test_tool_failure_falls_through_and_is_surfaced(self, harness):
        script, events, logged = harness
        script["fail"] = {"vector"}
        script["scores"] = {"graph": 0.80}

        state = await orchestrator.execute_subquestions_node(_state())

        errors = [e for e in events if e["type"] == "tool_call" and e["status"] == "error"]
        assert errors and errors[0]["tool"] == "vector"
        assert "backend down" in errors[0]["message"]
        escalation = [e for e in events if e["type"] == "escalation"][0]
        assert escalation["reason"].startswith("The vector tool failed")
        assert logged[0].new_confidence == 0.80
        assert state["sub_questions"][0]["status"] == "completed"

    async def test_all_tools_failing_marks_sub_question_failed(self, harness):
        script, events, _ = harness
        script["fail"] = {"vector", "graph", "vision"}
        state = await orchestrator.execute_subquestions_node(_state())
        assert state["sub_questions"][0]["status"] == "failed"
        final = [e for e in events if e["type"] == "sub_question_status"][-1]
        assert final["status"] == "failed"

    async def test_merged_raw_confidence_does_not_inflate_score(self, harness):
        """A high raw tool confidence (e.g. many graph rows) must not replace the self-critique score."""
        script, events, _ = harness
        script["scores"] = {"vector": 0.50, "graph": 0.65, "vision": 0.10}
        script["raw"] = {"vector": 0.7, "graph": 0.95}

        state = await orchestrator.execute_subquestions_node(_state())
        assert state["confidence_scores"]["SQ-1"] == 0.65
        final = [e for e in events if e["type"] == "sub_question_status"][-1]
        assert final["confidence"] == 0.65
        assert final["state"] == "escalate"

    async def test_no_sink_means_no_events_and_same_result(self, harness):
        """CLI/eval runs have no subscriber — the agent must behave identically."""
        script, events, _ = harness
        script["scores"] = {"vector": 0.85}
        state = _state()
        state["query_id"] = "Q-no-subscriber"
        result = await orchestrator.execute_subquestions_node(state)
        assert events == []
        assert result["confidence_scores"]["SQ-1"] == 0.85

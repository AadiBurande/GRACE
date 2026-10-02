"""
The baseline fallback: when GRACE's structure adds nothing — a text question
about one named company — or its evidence never reaches the confidence
threshold, the plain retrieve-and-answer path (mode A's) answers, and the
trace says so (AgentState.answer_path).
"""

from typing import Any, Dict

import pytest

from app.agents import orchestrator
from app.agents.decomposition import plain_text_question
from app.evaluation.baseline import BaselineResult
from app.models.retrieval import ConfidenceScore, SourceReference, SubQuestion, ToolName, ToolResult

SCHEMA = (
    "Relationship Types: HAS_CEO, BOARD_MEMBER, HAS_EXECUTIVE, AUDITED_BY\n"
    "Relationship Coverage (companies with data):\n"
    "  HAS_CEO: AMD, INTC\n"
    "  BOARD_MEMBER: AMD, INTC\n"
    "  HAS_EXECUTIVE: AMD, INTC\n"
    "  AUDITED_BY: INTC\n"
)


class TestPlainTextQuestion:
    @pytest.mark.parametrize("question", [
        "What was AMD's revenue in fiscal 2025?",
        "Which firm audits AMD?",                      # no audit edges for AMD
        "Why does AMD invest in chiplet designs?",
    ])
    def test_one_company_text_only(self, question):
        assert plain_text_question(question, SCHEMA)

    @pytest.mark.parametrize("question", [
        "Which firm audits Intel?",                    # the graph holds Intel's auditor
        "Who is AMD's CEO?",                           # leadership role
        "Compare AMD's and Intel's revenue.",          # two companies
        "What does AMD's stock performance graph compare against?",   # a chart
        "What does the company say about AI?",         # no company named
    ])
    def test_everything_else_stays_with_grace(self, question):
        assert not plain_text_question(question, SCHEMA)


def _baseline(answer="AMD's revenue was $34.6 billion.") -> BaselineResult:
    return BaselineResult(answer=answer, contexts=["Net revenue for 2025 was $34.6 billion.", "Other text."],
                          context_meta=[{"document_id": "DOC-AMD-10-K-2026", "section": "Item 7"},
                                        {"document_id": "DOC-AMD-10-K-2026", "section": "Item 1"}],
                          latency_s=1.5)


class TestRouting:
    @pytest.fixture(autouse=True)
    def plain_routing_on(self, monkeypatch):
        monkeypatch.setattr(orchestrator.settings, "baseline_for_plain_text", True)

    async def test_plain_question_skips_decomposition(self, monkeypatch):
        async def no_decomposition(**kw):
            raise AssertionError("a plain text question must not be decomposed")

        monkeypatch.setattr(orchestrator, "decompose_question", no_decomposition)
        state = {"user_question": "What was AMD's revenue in fiscal 2025?", "_schema_text": SCHEMA, "status": "x"}
        state = await orchestrator.decompose_node(state)
        assert state["answer_path"] == "baseline" and state["sub_questions"] == []
        assert orchestrator._after_decompose(state) == "baseline"

    async def test_off_by_default_keeps_grace(self, monkeypatch):
        """Measured on the Phase 3 "before" runs, GRACE beat the baseline on these questions (0.97 vs 0.87)."""
        monkeypatch.setattr(orchestrator.settings, "baseline_for_plain_text", False)

        async def decompose(question, schema_text):
            return [SubQuestion(id="SQ-1", question=question, preferred_tool=ToolName.VECTOR_SEARCH)]

        monkeypatch.setattr(orchestrator, "decompose_question", decompose)
        state = await orchestrator.decompose_node(
            {"user_question": "What was AMD's revenue in fiscal 2025?", "_schema_text": SCHEMA, "status": "x"})
        assert state.get("answer_path", "grace") == "grace" and len(state["sub_questions"]) == 1
        assert orchestrator._after_decompose(state) == "execute"


class TestWeakEvidence:
    """Falls back when synthesis verified no claim — not merely because a confidence score was low."""

    @staticmethod
    def _state() -> Dict[str, Any]:
        sq = SubQuestion(id="SQ-1", question="What does AMD say about chiplets?", preferred_tool=ToolName.VECTOR_SEARCH)
        return {"user_question": sq.question, "status": "executing", "sub_questions": [sq.model_dump()],
                "evidence": [], "confidence_scores": {"SQ-1": 0.45}}

    @staticmethod
    def _synthesis(monkeypatch, claims):
        async def synthesize(**kw):
            return {"final_answer": "answer", "claims": claims, "evidence_registry": []}

        monkeypatch.setattr(orchestrator, "synthesize_answer", synthesize)

    async def test_no_verified_claim_falls_back(self, monkeypatch):
        self._synthesis(monkeypatch, [{"claim": "x", "verified": False}])
        state = await orchestrator.synthesize_node(self._state())
        assert state["answer_path"] == "baseline_fallback" and "no verified claim" in state["fallback_reason"]
        assert orchestrator._after_synthesize(state) == "baseline"

    async def test_a_verified_claim_keeps_grace_even_at_low_confidence(self, monkeypatch):
        self._synthesis(monkeypatch, [{"claim": "x", "verified": True}])
        state = await orchestrator.synthesize_node(self._state())       # confidence 0.45 < 0.70
        assert state.get("answer_path", "grace") == "grace"
        assert orchestrator._after_synthesize(state) == "end"

    async def test_a_clarification_is_never_replaced(self, monkeypatch):
        self._synthesis(monkeypatch, [])
        state = self._state()
        state.update(sub_questions=[], resolved_company={"ticker": None, "candidates": ["A", "B"], "kind": "ambiguous"})
        state = await orchestrator.synthesize_node(state)
        assert state.get("answer_path", "grace") == "grace" and "Which company do you mean?" in state["final_answer"]

    async def test_switch_off_keeps_grace(self, monkeypatch):
        monkeypatch.setattr(orchestrator.settings, "baseline_on_weak_evidence", False)
        self._synthesis(monkeypatch, [])
        state = await orchestrator.synthesize_node(self._state())
        assert state.get("answer_path", "grace") == "grace"


class TestBaselineAnswer:
    async def test_answer_evidence_and_trace(self, monkeypatch):
        async def baseline(question):
            assert question == "What was AMD's revenue in fiscal 2025?"
            return _baseline()

        monkeypatch.setattr(orchestrator, "answer_baseline", baseline)
        state = await orchestrator.baseline_answer_node(
            {"user_question": "What was AMD's revenue in fiscal 2025?", "answer_path": "baseline", "status": "x"})
        assert state["final_answer"] == "AMD's revenue was $34.6 billion." and state["status"] == "done"
        assert [e["evidence_id"] for e in state["evidence_registry"]] == ["E1", "E2"]
        assert state["evidence_registry"][0]["document_id"] == "DOC-AMD-10-K-2026"
        entry = state["tool_history"][-1]
        assert (entry["tool"], entry["attempt"], entry["path"]) == ("vector", 1, "baseline")

    async def test_fallback_after_grace_keeps_its_trace_and_names_the_company(self, monkeypatch):
        async def baseline(question):
            return _baseline("It pioneered accelerated computing.")

        monkeypatch.setattr(orchestrator, "answer_baseline", baseline)
        state = await orchestrator.baseline_answer_node({
            "user_question": "What did the company pioneer?", "working_question": "What did NVIDIA pioneer?",
            "answer_path": "baseline_fallback", "status": "executing",
            "resolved_company": {"ticker": "NVDA", "name": "NVIDIA Corporation", "reason": "its filings match"},
            "tool_history": [{"sub_question_id": "SQ-1", "tool": "vector", "attempt": 1}],
        })
        assert state["final_answer"].startswith('Interpreting "the company" as NVIDIA Corporation')
        assert [e["attempt"] for e in state["tool_history"]] == [1, "baseline_fallback"]


class TestGraphWiring:
    async def test_compiled_graph_routes_a_plain_question_to_the_baseline(self, monkeypatch):
        monkeypatch.setattr(orchestrator.settings, "baseline_for_plain_text", True)

        async def schema_node(state):
            state["_schema_text"] = SCHEMA
            return state

        async def baseline(question):
            return _baseline()

        async def never(*a, **kw):
            raise AssertionError("GRACE's tools or synthesis ran for a plain question")

        monkeypatch.setattr(orchestrator, "fetch_schema_node", schema_node)
        monkeypatch.setattr(orchestrator, "answer_baseline", baseline)
        monkeypatch.setattr(orchestrator, "route_and_execute", never)
        monkeypatch.setattr(orchestrator, "synthesize_answer", never)
        final = await orchestrator.run_agent("What was AMD's revenue in fiscal 2025?")
        assert final.answer_path == "baseline" and final.status == "done"
        assert final.final_answer == "AMD's revenue was $34.6 billion."

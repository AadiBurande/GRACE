"""
Unit tests for per-sub-question synthesis (app/agents/synthesis.py).

Regression for multi-part answers that covered only one sub-question: all
evidence went into one prompt larger than the local model's context window,
and Ollama silently dropped its start.
"""

import json
import re

import pytest

from app.agents import synthesis
from app.agents.synthesis import (
    INSUFFICIENT_EVIDENCE_LEAD,
    EvidenceItem,
    _fit_to_context,
    synthesize_answer,
)
from app.models.retrieval import SourceReference, SubQuestion, ToolName, ToolResult

NVDA_TEXT = "We depend on TSMC to manufacture our GPUs, and supply is concentrated in Taiwan."
AMD_TEXT = "We rely on third-party foundries, including TSMC and GlobalFoundries, for our wafers."


def _vector_result(doc: str, text: str) -> ToolResult:
    content = f"Found 1 relevant chunk(s):\n\n  [1] (similarity=0.71) {doc} | Item 1A Risk Factors | pages 20-30\n      {text}"
    return ToolResult(
        content=content,
        source_refs=[SourceReference(source_type="text_chunk", document_id=doc, page=20, chunk_id=f"{doc}-c1")],
        raw_confidence=0.71,
        latency_ms=10.0,
        tool_name=ToolName.VECTOR_SEARCH,
    )


class FakeLLM:
    """Answers map prompts per sub-question and the final summary prompt."""

    def __init__(self, answers):
        self.answers = answers  # sub-question text → map payload
        self.prompts = []

    async def generate(self, prompt, **kwargs):
        self.prompts.append(prompt)
        if prompt.startswith("Question:") and "Verified findings" in prompt:
            return json.dumps({"summary": "NVIDIA depends on TSMC, while AMD uses TSMC and GlobalFoundries."})
        sq = re.search(r"Sub-question to answer now: (.+)", prompt).group(1).strip()
        ids = re.findall(r"^\[(E\d+)\]", prompt, re.M)
        payload = self.answers[sq]
        return json.dumps(payload(ids) if callable(payload) else payload)


@pytest.fixture
def two_company_case(monkeypatch):
    sqs = [
        SubQuestion(id="SQ-N", question="What supply risks does NVIDIA disclose?", preferred_tool=ToolName.VECTOR_SEARCH),
        SubQuestion(id="SQ-A", question="What supply risks does AMD disclose?", preferred_tool=ToolName.VECTOR_SEARCH),
    ]
    evidence = [_vector_result("DOC-NVDA-10-K-2026", NVDA_TEXT), _vector_result("DOC-AMD-10-K-2026", AMD_TEXT)]
    llm = FakeLLM({
        sqs[0].question: lambda ids: {
            "claims": [{"claim": "NVIDIA depends on TSMC to manufacture its GPUs.", "evidence_ids": ids[:1]}],
            "answerable": True, "gap": "",
        },
        sqs[1].question: lambda ids: {
            "claims": [{"claim": "AMD relies on third-party foundries including TSMC and GlobalFoundries.", "evidence_ids": ids[:1]}],
            "answerable": True, "gap": "",
        },
    })
    monkeypatch.setattr(synthesis, "get_llm_provider", lambda: llm)
    return sqs, evidence, llm


class TestCoverage:
    async def test_every_sub_question_gets_its_own_call_and_claims(self, two_company_case):
        sqs, evidence, llm = two_company_case
        out = await synthesize_answer("Compare NVIDIA and AMD supply risk", sqs, evidence, {}, ["SQ-N", "SQ-A"])

        map_prompts = [p for p in llm.prompts if "Sub-question to answer now" in p]
        assert len(map_prompts) == 2
        # Each map call sees only its own sub-question's evidence
        assert "GlobalFoundries" not in map_prompts[0] and "GlobalFoundries" in map_prompts[1]

        claims = out["claims"]
        assert [c["sub_question_id"] for c in claims] == ["SQ-N", "SQ-A"]
        assert all(c["verified"] for c in claims)
        assert out["final_answer"].startswith("NVIDIA depends on TSMC, while AMD")

    async def test_unanswerable_sub_question_reports_a_gap(self, two_company_case):
        sqs, evidence, llm = two_company_case
        llm.answers[sqs[1].question] = {
            "claims": [], "answerable": False, "gap": "The evidence does not name AMD's suppliers.",
        }
        out = await synthesize_answer("Compare NVIDIA and AMD supply risk", sqs, evidence, {}, ["SQ-N", "SQ-A"])
        assert "Not found: The evidence does not name AMD's suppliers." in out["final_answer"]
        assert out["gaps"] == ["The evidence does not name AMD's suppliers."]

    async def test_no_verified_claims_gives_insufficient_evidence_answer(self, two_company_case):
        sqs, evidence, llm = two_company_case
        for sq in sqs:
            llm.answers[sq.question] = {"claims": [], "answerable": False, "gap": ""}
        out = await synthesize_answer("Is there any board overlap?", sqs, evidence, {"SQ-N": 0.3, "SQ-A": 0.3}, ["SQ-N", "SQ-A"])
        assert out["final_answer"].startswith(INSUFFICIENT_EVIDENCE_LEAD)
        assert out["claims"] == []
        # No summary call is made when nothing was verified
        assert not any(p.startswith("Question:") for p in llm.prompts)

    async def test_unsupported_claim_is_kept_but_unverified(self, two_company_case):
        sqs, evidence, llm = two_company_case
        llm.answers[sqs[0].question] = lambda ids: {
            "claims": [{"claim": "NVIDIA recorded $4,737 million of inventory write-downs.", "evidence_ids": ids[:1]}],
            "answerable": True, "gap": "",
        }
        out = await synthesize_answer("Compare NVIDIA and AMD supply risk", sqs, evidence, {}, ["SQ-N", "SQ-A"])
        nvda = [c for c in out["claims"] if c["sub_question_id"] == "SQ-N"][0]
        assert nvda["verified"] is False
        assert "(unverified)" in out["final_answer"]


class TestPromptBudget:
    def test_fit_to_context_keeps_highest_similarity_items(self, monkeypatch):
        monkeypatch.setattr(synthesis.settings, "llm_num_ctx", 1200)
        items = [
            EvidenceItem(evidence_id=f"E{i}", text="x" * 500, similarity=0.5 + i / 100) for i in range(1, 11)
        ]
        kept = _fit_to_context(items, fixed_chars=500, max_output_tokens=300)
        assert 0 < len(kept) < len(items)
        assert [k.evidence_id for k in kept] == [f"E{i}" for i in range(10, 10 - len(kept), -1)]


def test_a_whole_board_reaches_the_answer_prompt():
    """Eleven board rows are about 2,500 characters: all of them must be in the evidence the model reads."""
    from app.agents.synthesis import _format_evidence, build_evidence_registry, whole_rows
    from app.models.retrieval import ToolName, ToolResult

    names = [f"Director Number{i:02d}" for i in range(1, 12)]
    rows = [f"  {i}. company: Intel Corporation, person: {n}, title: Chair of the Talent and Compensation Committee, "
            f"reported_in_filings: from 2025-03-27 to the latest filing, status: current, interim: False, "
            f"source_document_id: DOC-INTC-DEF14A-2025" for i, n in enumerate(names, 1)]
    content = "Found 11 result(s):\n" + "\n".join(rows)
    assert len(content) > 2000
    result = ToolResult(content=content, source_refs=[], raw_confidence=0.9, latency_ms=1.0,
                        tool_name=ToolName.GRAPH_QUERY, metadata={"cypher": "MATCH (c) RETURN c"})
    items = build_evidence_registry([result], ["sq1"])
    block = _format_evidence(items)
    assert all(n in block for n in names)

    # a result too long to show in full is cut between rows, and says so
    long = "Found 60 result(s):\n" + "\n".join(rows * 6)
    cut = whole_rows(long)
    assert len(cut) <= 3600 and cut.endswith("more rows not shown)")
    assert all(line.endswith("DOC-INTC-DEF14A-2025") for line in cut.split("\n")[1:-1])

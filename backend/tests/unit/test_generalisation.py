"""
Questions phrased unlike the eval set — the fixes behind them.

Regression for an internet question GRACE answered wrongly: "What were the
pivotal strategic decisions that allowed the company to anticipate the AI
boom and become the dominant supplier for data centers?" It names no
company, so retrieval searched all 42 filings, never reached NVIDIA's 10-K,
mixed KLA and Lam text into one answer, escalated a strategy question to the
graph and to vision, and answered confidently at 0.45.
"""

import pytest

from app.agents import synthesis
from app.agents.synthesis import PARTIAL_EVIDENCE_LEAD, EvidenceItem, only_asked_companies, synthesize_answer
from app.models.provenance import Claim
from app.models.retrieval import SourceReference, SubQuestion, ToolName, ToolResult
from app.provenance.validator import validate_claims
from app.tools import company_resolver as cr
from app.tools import vector_search_tool as vs

AI_BOOM = ("What were the pivotal strategic decisions that allowed the company to anticipate the AI boom "
           "and become the dominant supplier for data centers?")


class TestTrigger:
    def test_unnamed_singular_company(self):
        assert cr.needs_resolution(AI_BOOM)
        assert cr.needs_resolution("Who founded the firm and when?")

    def test_named_or_plural_questions_are_left_alone(self):
        assert not cr.needs_resolution("What strategic decisions did NVIDIA make about data centers?")
        assert not cr.needs_resolution("Which companies rely on TSMC?")
        assert not cr.needs_resolution("What risks does each of the companies disclose?")


class TestResolution:
    @pytest.fixture
    def scripted(self, monkeypatch):
        state = {"vote": [("NVDA", 9.0), ("AMD", 4.0), ("INTC", 2.0), ("KLAC", 1.0)], "pick": "NVDA"}

        async def vote(question):
            return state["vote"]

        async def pick(question):
            return cr._Pick(ticker=state["pick"], reason="dominant data-center AI supplier")

        monkeypatch.setattr(cr, "corpus_vote", vote)
        monkeypatch.setattr(cr, "_llm_pick", pick)
        return state

    async def test_vote_and_model_agree(self, scripted):
        res = await cr.resolve_implicit_company(AI_BOOM)
        assert res.triggered and res.ticker == "NVDA" and res.name == "NVIDIA Corporation"
        rewritten = cr.rewrite_question(AI_BOOM, res)
        assert "allowed NVIDIA Corporation to anticipate" in rewritten

    async def test_described_company_wins_even_when_others_use_the_words_more(self, scripted):
        # The live failure: AMD's filings matched the wording best, NVIDIA ranked 5th
        scripted["vote"] = [("AMD", 7.2), ("INTC", 6.5), ("AVGO", 2.1), ("KLAC", 1.5), ("NVDA", 1.4)]
        res = await cr.resolve_implicit_company(AI_BOOM)
        assert res.ticker == "NVDA"

    async def test_pick_without_matching_filings_is_unclear_never_guessed(self, scripted):
        scripted["pick"] = "TXN"
        res = await cr.resolve_implicit_company(AI_BOOM)
        assert res.triggered and not res.resolved
        assert res.candidates == ["NVIDIA Corporation", "Advanced Micro Devices", "Intel Corporation"]
        assert "NVIDIA Corporation" in cr.clarification_answer(res)

    async def test_model_says_unclear(self, scripted):
        scripted["pick"] = "unclear"
        assert not (await cr.resolve_implicit_company(AI_BOOM)).resolved

    async def test_not_triggered_does_no_work(self, monkeypatch):
        async def boom(*a):
            raise AssertionError("no retrieval for a named company")

        monkeypatch.setattr(cr, "corpus_vote", boom)
        assert not (await cr.resolve_implicit_company("Who is NVIDIA's CEO?")).triggered


class _Collection:
    def __init__(self):
        self.calls = 0

    def query(self, query_embeddings, n_results, include, where=None):
        self.calls += 1
        # The question's embedding finds chunk A; the filing-language passage finds chunk B (closer)
        if query_embeddings[0] == [1.0]:
            ids, dist = ["CH-A"], [0.30]
        else:
            ids, dist = ["CH-B", "CH-A"], [0.10, 0.35]
        return {
            "documents": [[f"text {i}." for i in ids]],
            "metadatas": [[{"document_id": "DOC-NVDA-10-K-2026", "section": "Item 1", "page_start": 1,
                            "page_end": 2, "parent_chunk_id": ""} for _ in ids]],
            "distances": [dist],
            "ids": [ids],
        }


class _LLM:
    def __init__(self):
        self.generated = 0

    async def embed(self, texts):
        return [[1.0]] + [[2.0]] * (len(texts) - 1)

    async def generate(self, prompt, **kw):
        self.generated += 1
        return "We pioneered accelerated computing and invested in the CUDA platform."


class TestQueryExpansion:
    @pytest.fixture
    def env(self, monkeypatch):
        coll, llm = _Collection(), _LLM()
        monkeypatch.setattr(vs, "get_llm_provider", lambda: llm)
        monkeypatch.setattr(vs, "get_embedder", lambda: llm)
        monkeypatch.setattr(vs.chroma_client, "get_or_create_collection", lambda *a, **k: coll)
        monkeypatch.setattr(vs.settings, "retrieval_section_boost", False)
        monkeypatch.setattr(vs.settings, "retrieval_query_expansion", True)
        return coll, llm

    async def test_strategy_question_searches_with_both_and_merges(self, env):
        coll, llm = env
        r = await vs.run_vector_search("How did NVIDIA position itself for AI in data centers?")
        assert llm.generated == 1 and coll.calls == 2
        assert [ref.chunk_id for ref in r.source_refs] == ["CH-B", "CH-A"]   # merged, best distance first
        assert r.metadata["query_expanded"] is True
        assert r.raw_confidence == pytest.approx(0.70)                       # the question's own best match

    async def test_lookup_question_makes_no_extra_call(self, env):
        coll, llm = env
        r = await vs.run_vector_search("Which firm audits NVIDIA?")
        assert llm.generated == 0 and coll.calls == 1 and r.metadata["query_expanded"] is False

    async def test_forced_expansion(self, env):
        coll, llm = env
        await vs.run_vector_search("Which firm audits NVIDIA?", expand_query=True)
        assert llm.generated == 1


def _item(eid, doc, tool="vector"):
    return EvidenceItem(evidence_id=eid, document_id=doc, tool=tool, text="We pioneered accelerated computing.")


class TestOneCompanyAnswers:
    def test_other_companies_filings_are_dropped(self):
        items = [_item("E1", "DOC-NVDA-10-K-2026"), _item("E2", "DOC-KLAC-10-K-2026"),
                 _item("E3", "Knowledge Graph", tool="graph")]
        kept = only_asked_companies("What strategy did NVIDIA Corporation follow?", items)
        assert [i.evidence_id for i in kept] == ["E1", "E3"]

    def test_open_questions_and_all_foreign_are_left_alone(self):
        items = [_item("E1", "DOC-KLAC-10-K-2026")]
        assert only_asked_companies("Which companies sell inspection tools?", items) == items
        assert only_asked_companies("What does NVIDIA say?", items) == items      # validator flags it instead

    def test_validator_flags_a_claim_citing_another_company(self):
        claim = Claim(claim="NVIDIA pioneered accelerated computing.", source_ids=["E1"], evidence_ids=["E1"])
        out = validate_claims([claim], {"E1": _item("E1", "DOC-KLAC-10-K-2026")}, "What does NVIDIA say?")
        assert not out[0].verified and "another company's filing" in out[0].validation_notes[-1]


class TestPartialAnswers:
    async def test_low_confidence_answer_is_marked_partial(self, monkeypatch):
        import json

        class LLM:
            async def generate(self, prompt, **kw):
                if "Verified findings" in prompt:
                    return json.dumps({"summary": "NVIDIA pioneered accelerated computing."})
                return json.dumps({"claims": [{"claim": "NVIDIA pioneered accelerated computing.",
                                               "evidence_ids": ["E1"]}], "answerable": True, "gap": ""})

        monkeypatch.setattr(synthesis, "get_llm_provider", lambda: LLM())
        sq = SubQuestion(id="SQ-1", question="What strategy did NVIDIA follow?", preferred_tool=ToolName.VECTOR_SEARCH)
        ev = ToolResult(
            content=("Found 1 relevant chunk(s):\n\n  [1] (similarity=0.71) DOC-NVDA-10-K-2026 | Item 1 Business | "
                     "pages 3-5\n      NVIDIA pioneered accelerated computing."),
            source_refs=[SourceReference(source_type="text_chunk", document_id="DOC-NVDA-10-K-2026", chunk_id="c1")],
            raw_confidence=0.7, tool_name=ToolName.VECTOR_SEARCH,
        )
        low = await synthesize_answer("What strategy did NVIDIA follow?", [sq], [ev], {"SQ-1": 0.45}, ["SQ-1"])
        high = await synthesize_answer("What strategy did NVIDIA follow?", [sq], [ev], {"SQ-1": 0.78}, ["SQ-1"])
        assert low["final_answer"].startswith(PARTIAL_EVIDENCE_LEAD)
        assert not high["final_answer"].startswith(PARTIAL_EVIDENCE_LEAD)


class TestNarrativeStaysWhole:
    def _split(self):
        return [SubQuestion(question=q, preferred_tool=ToolName.VECTOR_SEARCH) for q in (
            "What strategic decisions did NVIDIA make?", "What key suppliers did NVIDIA identify?")]

    def test_single_company_strategy_question_is_one_text_step(self):
        from app.agents.decomposition import keep_narrative_whole
        q = AI_BOOM.replace("the company", "NVIDIA Corporation")
        out = keep_narrative_whole(q, self._split(), "")
        assert [(s.question, s.preferred_tool) for s in out] == [(q, ToolName.VECTOR_SEARCH)]

    def test_comparisons_leadership_numbers_and_charts_are_still_split(self):
        from app.agents.decomposition import keep_narrative_whole
        for q in (
            "How do NVIDIA and AMD describe their data center strategy?",
            "Who is Texas Instruments' CEO, and why does TI invest in 300mm capacity?",
            "By how much did AMD's net revenue increase from 2024 to 2025?",
            "How does NVIDIA's stock performance graph compare with the Nasdaq 100?",
        ):
            assert len(keep_narrative_whole(q, self._split(), "")) == 2, q

    def test_numeric_how_questions_are_not_narrative(self):
        assert not vs._NARRATIVE_Q.search("How much did NVIDIA's revenue grow in fiscal 2026?")
        assert vs._NARRATIVE_Q.search("How did NVIDIA build its data center business?")


def test_person_anchored_questions_are_not_resolved_by_description():
    assert not cr.needs_resolution("Who is the CFO of the company whose CEO is Lisa Su?")
    assert not cr.needs_resolution("Who is the CFO of the company led by Timothy Archer?")


def test_chart_questions_need_chart_wording():
    from app.tools.vision_analysis_tool import is_chart_question
    assert is_chart_question("Which indices does NVIDIA's stock performance graph compare against?")
    assert is_chart_question("How did compensation actually paid to Intel's CEO compare with TSR?")
    assert not is_chart_question("What revenue figures did NVIDIA report for fiscal 2026?")
    assert not is_chart_question("Why does TI invest in 300mm capacity? What does its 10-K say about this investment?")

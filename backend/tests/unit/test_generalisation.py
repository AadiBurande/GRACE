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


COMPANIES = {
    "NVDA": {"name": "NVIDIA Corporation", "hq_city": "Santa Clara", "hq_state": "California",
             "hq_document_id": "DOC-NVDA-10-K-2026", "industry": "accelerated computing",
             "products": ["GPUs", "CUDA"], "profile": "NVIDIA invented the GPU and pioneered accelerated computing.",
             "profile_document_id": "DOC-NVDA-10-K-2026"},
    "AMD": {"name": "Advanced Micro Devices", "hq_city": "Santa Clara", "hq_state": "California",
            "hq_document_id": "DOC-AMD-10-K-2026", "industry": "semiconductors", "products": ["CPUs", "GPUs"],
            "profile": "AMD makes CPUs and GPUs for data centers.", "profile_document_id": "DOC-AMD-10-K-2026"},
    "INTC": {"name": "Intel Corporation", "hq_city": "Santa Clara", "hq_state": "California",
             "hq_document_id": "DOC-INTC-10-K-2026", "industry": "semiconductors", "products": ["CPUs"],
             "profile": "Intel makes CPUs and runs foundry services.", "profile_document_id": "DOC-INTC-10-K-2026"},
    "KLAC": {"name": "KLA Corporation", "hq_city": "Milpitas", "hq_state": "California",
             "hq_document_id": "DOC-KLAC-10-K-2026", "industry": "process control", "products": ["inspection"],
             "profile": "KLA provides process control solutions.", "profile_document_id": "DOC-KLAC-10-K-2026"},
    "MU": {"name": "Micron Technology", "hq_city": "Boise", "hq_state": "Idaho", "hq_document_id": "DOC-MU-10-K-2025",
           "industry": "memory and storage", "products": ["DRAM", "NAND", "NOR"],
           "profile": "Micron makes DRAM, NAND and NOR memory.", "profile_document_id": "DOC-MU-10-K-2025"},
}


async def keyword_scores(query, texts):
    """Stand-in for the reranker: share of the description's words found in the text."""
    words = [w for w in query.lower().replace("the company ", "").split() if len(w) > 2]
    return [round(sum(w in t.lower() for w in words) / len(words), 2) if words else 0.0 for t in texts]


class TestDataGroundedResolution:
    @pytest.fixture
    def scripted(self, monkeypatch):
        state = {"constraints": cr._Constraints(), "passages": [], "extracted": 0}

        async def extract(question):
            state["extracted"] += 1
            return state["constraints"]

        async def attributes():
            return COMPANIES

        async def passages(description):
            return state["passages"]

        monkeypatch.setattr(cr, "extract_constraints", extract)
        monkeypatch.setattr(cr, "company_attributes", attributes)
        monkeypatch.setattr(cr, "_filing_passages", passages)
        return state

    async def test_headquarters_alone_identifies_the_company(self, scripted):
        scripted["constraints"] = cr._Constraints(hq_city="Milpitas", hq_state="California")
        res = await cr.resolve_implicit_company("What does the company headquartered in Milpitas, California sell?",
                                                score_fn=keyword_scores)
        assert (res.ticker, res.kind) == ("KLAC", "resolved")
        assert "DOC-KLAC-10-K-2026" in res.reason and "Milpitas" in res.reason

    async def test_a_shared_headquarters_asks_which_company(self, scripted):
        scripted["constraints"] = cr._Constraints(hq_city="Santa Clara")
        res = await cr.resolve_implicit_company("What does the company headquartered in Santa Clara make?",
                                                score_fn=keyword_scores)
        assert res.kind == "ambiguous" and not res.resolved
        assert set(res.candidates) == {"NVIDIA Corporation", "Advanced Micro Devices", "Intel Corporation"}
        assert "Which company do you mean?" in cr.clarification_answer(res)

    async def test_no_matching_company_is_said_plainly(self, scripted):
        scripted["constraints"] = cr._Constraints(hq_city="Austin")
        res = await cr.resolve_implicit_company("What does the company headquartered in Austin make?",
                                                score_fn=keyword_scores)
        assert res.kind == "none" and not res.candidates
        answer = cr.clarification_answer(res)
        assert "no indexed company is headquartered in Austin" in answer and "Which company do you mean?" in answer

    async def test_a_description_only_one_company_meets(self, scripted):
        scripted["constraints"] = cr._Constraints(descriptors=["invented the GPU"])
        res = await cr.resolve_implicit_company("In what year did the company that invented the GPU introduce CUDA?",
                                                score_fn=keyword_scores)
        assert (res.ticker, res.kind) == ("NVDA", "resolved")
        assert "DOC-NVDA-10-K-2026" in res.reason

    async def test_filing_passages_count_as_evidence(self, scripted):
        scripted["constraints"] = cr._Constraints(descriptors=["ramping 300mm fabs"])
        scripted["passages"] = [("DOC-INTC-10-K-2026", "Intel is ramping 300mm fabs in Arizona.")]
        res = await cr.resolve_implicit_company("Where is the company ramping 300mm fabs?", score_fn=keyword_scores)
        assert res.ticker == "INTC" and "DOC-INTC-10-K-2026" in res.reason

    async def test_a_description_several_meet_equally_asks(self, scripted):
        scripted["constraints"] = cr._Constraints(descriptors=["makes CPUs"])
        res = await cr.resolve_implicit_company("What does the company that makes CPUs say about AI?",
                                                score_fn=keyword_scores)
        assert res.kind == "ambiguous"
        assert {"Advanced Micro Devices", "Intel Corporation"} <= set(res.candidates)

    async def test_a_split_list_is_scored_as_one_description(self, scripted):
        # The model split "makes DRAM, NAND and NOR memory" into fragments; scored together they still fit Micron
        scripted["constraints"] = cr._Constraints(descriptors=["makes DRAM", "makes NAND", "makes NOR memory"])
        res = await cr.resolve_implicit_company("Which brands does the company that makes DRAM, NAND and NOR "
                                                "memory use?", score_fn=keyword_scores)
        assert res.ticker == "MU"

    async def test_nothing_matching_says_so_and_offers_the_closest(self, scripted):
        scripted["constraints"] = cr._Constraints(descriptors=["builds rockets"])
        res = await cr.resolve_implicit_company("What does the company that builds rockets say?",
                                                score_fn=keyword_scores)
        assert res.kind == "none" and not res.resolved
        assert "Which company do you mean?" in cr.clarification_answer(res)

    def test_the_quote_is_the_matching_sentence(self):
        text = "Age: 62 Director Since: 1993. NVIDIA invented the GPU in 1999. It sells platforms."
        assert cr._quote(text, "invented the GPU") == "NVIDIA invented the GPU in 1999."

    async def test_a_clear_leader_among_several_matches_is_used(self, scripted):
        scripted["constraints"] = cr._Constraints(descriptors=["makes DRAM NAND NOR memory"])
        res = await cr.resolve_implicit_company("Which brands does the company that makes DRAM, NAND and NOR "
                                                "memory use?", score_fn=keyword_scores)
        assert res.ticker == "MU"

    async def test_without_a_reranker_descriptions_never_decide(self, scripted, monkeypatch):
        monkeypatch.setattr(cr, "reranker_enabled", lambda: False)
        scripted["constraints"] = cr._Constraints(descriptors=["invented the GPU"])
        res = await cr.resolve_implicit_company("In what year did the company that invented the GPU introduce CUDA?")
        assert res.kind == "ambiguous" and not res.resolved

    async def test_no_description_at_all_asks_without_listing_arbitrary_companies(self, scripted):
        scripted["constraints"] = cr._Constraints()
        res = await cr.resolve_implicit_company("What does the company say about tariffs?", score_fn=keyword_scores)
        assert res.kind == "ambiguous" and res.candidates == []
        assert "Which company do you mean?" in cr.clarification_answer(res)

    async def test_not_triggered_does_no_work(self, scripted):
        assert not (await cr.resolve_implicit_company("Who is NVIDIA's CEO?")).triggered
        assert scripted["extracted"] == 0


class TestConstraintCleaning:
    def test_only_what_the_question_says_survives(self):
        q = "In what year did the company that invented the GPU introduce CUDA?"
        raw = cr._Constraints(hq_city="Santa Clara", person="Jensen Huang",
                              descriptors=["invented the GPU", "NVIDIA", "the leading AI chipmaker"])
        cleaned = cr.clean_constraints(q, raw)
        assert cleaned.descriptors == ["invented the GPU"]          # no company name, nothing added
        assert cleaned.hq_city == "" and cleaned.person == ""       # not in the question

    def test_state_abbreviations_match(self):
        assert cr._same_place("California", "CA") and cr._same_place("Dallas", "dallas")
        assert not cr._same_place("Texas", "California")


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
    """Direct answers: "Partial answer" only when part of the question is genuinely unanswered."""

    @staticmethod
    def _llm(monkeypatch):
        import json

        class LLM:
            async def generate(self, prompt, **kw):
                if "Verified findings" in prompt:
                    return json.dumps({"summary": "NVIDIA pioneered accelerated computing."})
                if "suppliers" in prompt.split("Sub-question to answer now:")[1].split("\n")[0]:
                    return json.dumps({"claims": [], "answerable": False, "gap": "no supplier list"})
                return json.dumps({"claims": [{"claim": "NVIDIA pioneered accelerated computing.",
                                               "evidence_ids": ["E1"]}], "answerable": True, "gap": ""})

        monkeypatch.setattr(synthesis, "get_llm_provider", lambda: LLM())

    @staticmethod
    def _evidence() -> ToolResult:
        return ToolResult(
            content=("Found 1 relevant chunk(s):\n\n  [1] (similarity=0.71) DOC-NVDA-10-K-2026 | Item 1 Business | "
                     "pages 3-5\n      NVIDIA pioneered accelerated computing."),
            source_refs=[SourceReference(source_type="text_chunk", document_id="DOC-NVDA-10-K-2026", chunk_id="c1")],
            raw_confidence=0.7, tool_name=ToolName.VECTOR_SEARCH,
        )

    async def test_low_confidence_alone_does_not_make_an_answer_partial(self, monkeypatch):
        self._llm(monkeypatch)
        sq = SubQuestion(id="SQ-1", question="What strategy did NVIDIA follow?", preferred_tool=ToolName.VECTOR_SEARCH)
        out = await synthesize_answer("What strategy did NVIDIA follow?", [sq], [self._evidence()],
                                      {"SQ-1": 0.45}, ["SQ-1"])
        assert out["final_answer"].startswith("NVIDIA pioneered accelerated computing.")
        assert PARTIAL_EVIDENCE_LEAD not in out["final_answer"] and "Not found" not in out["final_answer"]

    async def test_a_genuinely_missing_part_is_marked_partial(self, monkeypatch):
        self._llm(monkeypatch)
        sqs = [SubQuestion(id="SQ-1", question="What strategy did NVIDIA follow?", preferred_tool=ToolName.VECTOR_SEARCH),
               SubQuestion(id="SQ-2", question="Who are NVIDIA's suppliers?", preferred_tool=ToolName.VECTOR_SEARCH)]
        out = await synthesize_answer("What strategy did NVIDIA follow, and who are its suppliers?", sqs,
                                      [self._evidence(), self._evidence()], {"SQ-1": 0.9, "SQ-2": 0.3},
                                      ["SQ-1", "SQ-2"])
        assert out["final_answer"].startswith(PARTIAL_EVIDENCE_LEAD)
        assert "Not found: no supplier list" in out["final_answer"]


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

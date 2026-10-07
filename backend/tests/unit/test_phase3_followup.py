"""
Follow-up fixes after the Phase 3 report, developed on the old eval sets only:

- graph dates are filing dates and are worded that way wherever an answer reads them;
- a board-overlap question about two companies is one graph lookup;
- every model call uses the configured temperature (0) and seed, and truncated generations are counted;
- a clarification request is scored by rule: correct only if the reference marks the question ambiguous.
"""

import json
from pathlib import Path

import pytest

from app.agents.decomposition import keep_role_lookup_whole
from app.config.settings import settings
from app.evaluation import metrics
from app.llm import stats
from app.llm.ollama_provider import OllamaProvider
from app.models.retrieval import SubQuestion, ToolName
from app.provenance.tracker import build_source_records
from app.tools import company_resolver as cr
from app.tools.graph_query_tool import FILING_DATES_NOTE, LATEST_FILING, _records_to_text

ALL = "AMAT, AMD, AVGO, INTC, KLAC, LRCX, MU, NVDA, QCOM, TXN"
SCHEMA = (
    "Relationship Types: HAS_CEO, BOARD_MEMBER, HAS_EXECUTIVE\n\n"
    "Relationship Coverage (companies with data):\n"
    f"  HAS_CEO: {ALL}\n  BOARD_MEMBER: {ALL}\n  HAS_EXECUTIVE: {ALL}\n"
)


class TestFilingDateWording:
    ROWS = [
        {"company": "Intel Corporation", "person": "David Zinsner", "title": "Interim Co-Chief Executive Officer",
         "valid_from": "2025-01-31", "valid_to": "2025-03-27", "interim": True},
        {"company": "Intel Corporation", "person": "Lip-Bu Tan", "title": "Chief Executive Officer",
         "valid_from": "2025-03-27", "valid_to": None, "interim": False},
    ]

    def test_evidence_text_names_the_dates_as_filing_dates(self):
        text = _records_to_text(self.ROWS)
        assert FILING_DATES_NOTE in text
        assert ("person: David Zinsner, title: Interim Co-Chief Executive Officer, "
                "reported_in_filings: from 2025-01-31 to 2025-03-27, status: earlier (no longer reported), "
                "interim: True") in text
        assert f"reported_in_filings: from 2025-03-27 to {LATEST_FILING}, status: current" in text
        assert "valid_from" not in text and "valid_to" not in text      # nothing reads as a start or end date

    def test_joined_column_is_the_first_filing_that_reported_it(self):
        text = _records_to_text([{"person": "KC McClure", "joined": "2026-03-20"}])
        assert "first_reported_in_filing_dated: 2026-03-20" in text

    def test_rows_without_dates_get_no_note(self):
        assert "Note:" not in _records_to_text([{"company": "AMD", "person": "Lisa Su"}])

    def test_provenance_record_reads_the_filing_dates_and_skips_the_note(self):
        def record(rows):
            return build_source_records([{"evidence_id": "E1", "tool": "graph", "document_id": "Knowledge Graph",
                                          "text": _records_to_text(rows), "cypher": "MATCH (c)-[r:HAS_CEO]->(p)"}])[0]

        current, earlier = record(self.ROWS[1:]), record(self.ROWS[:1])
        assert len(current["rows"]) == 1 and "Note" not in current["rows"][0]
        assert (current["valid_from"], current["valid_to"]) == ("2025-03-27", None)      # still reported
        assert (earlier["valid_from"], earlier["valid_to"]) == ("2025-01-31", "2025-03-27")
        assert earlier["rows"][0]["status"] == "earlier (no longer reported)"

    def test_saved_runs_with_the_old_keys_still_parse(self):
        record = build_source_records([{"evidence_id": "E1", "tool": "graph", "text": (
            "Found 1 result(s):\n  1. person: Pat Gelsinger, valid_from: 2024-01-26, valid_to: 2025-01-31")}])[0]
        assert (record["valid_from"], record["valid_to"]) == ("2024-01-26", "2025-01-31")

    def test_answer_prompts_forbid_service_dates_and_invented_dates(self):
        from app.agents import synthesis

        assert "Never state a date, year or figure that is not written in the evidence" in synthesis._SYNTHESIS_SYSTEM
        prompt = synthesis._build_summary_prompt("q", "findings")
        assert 'never rewrite it as "served from' in prompt and "add none of your own" in prompt


class TestSummaryCannotInventNumbers:
    """A summary that adds a date or figure of its own is replaced by the verified claims."""

    @staticmethod
    async def _answer(monkeypatch, summary):
        from app.agents import synthesis
        from app.models.retrieval import SourceReference, ToolResult

        class LLM:
            async def generate(self, prompt, **kw):
                if "Verified findings" in prompt:
                    return json.dumps({"summary": summary})
                return json.dumps({"claims": [{"claim": "Intel's interim co-CEOs were David Zinsner and Michelle "
                                                         "Johnston Holthaus.", "evidence_ids": ["E1"]}],
                                   "answerable": True, "gap": ""})

        monkeypatch.setattr(synthesis, "get_llm_provider", lambda: LLM())
        sq = SubQuestion(id="SQ-1", question="Who were Intel's interim co-CEOs?", preferred_tool=ToolName.GRAPH_QUERY)
        ev = ToolResult(content=_records_to_text([
            {"person": "David Zinsner", "valid_from": "2025-01-31", "valid_to": "2025-03-27"},
            {"person": "Michelle Johnston Holthaus", "valid_from": "2025-01-31", "valid_to": "2025-03-27"}]),
            source_refs=[SourceReference(source_type="graph_relationship")], raw_confidence=0.8,
            tool_name=ToolName.GRAPH_QUERY)
        out = await synthesis.synthesize_answer("Who were Intel's interim co-CEOs before Lip-Bu Tan?", [sq], [ev],
                                                {"SQ-1": 0.9}, ["SQ-1"])
        return out["final_answer"]

    async def test_invented_years_are_dropped(self, monkeypatch):
        answer = await self._answer(monkeypatch, "They were David Zinsner and Michelle Johnston Holthaus, "
                                                 "reported in filings from 2023 to 2024.")
        assert "2023" not in answer and "2024" not in answer
        assert answer.startswith("Intel's interim co-CEOs were David Zinsner and Michelle Johnston Holthaus.")

    async def test_a_faithful_summary_is_kept(self, monkeypatch):
        answer = await self._answer(monkeypatch, "David Zinsner and Michelle Johnston Holthaus.")
        assert answer.startswith("David Zinsner and Michelle Johnston Holthaus.")


class TestOverlapIsOneLookup:
    @staticmethod
    def _split():
        return [SubQuestion(question="Who are the board members of AMD?", preferred_tool=ToolName.GRAPH_QUERY),
                SubQuestion(question="Who are the board members of Lam Research?", preferred_tool=ToolName.GRAPH_QUERY)]

    @pytest.mark.parametrize("question", [
        "Do AMD and Lam Research have a director in common?",
        "Is there any overlap between the board members of NVIDIA and Intel?",
        "Do Micron and Texas Instruments share any directors?",
    ])
    def test_two_company_overlap_question_stays_whole(self, question):
        out = keep_role_lookup_whole(question, self._split(), SCHEMA)
        assert [(s.question, s.preferred_tool) for s in out] == [(question, ToolName.GRAPH_QUERY)]

    def test_a_second_clause_keeps_the_decomposition(self):
        q = "Do AMD and Intel share any board members, and what do they say about AI?"
        assert len(keep_role_lookup_whole(q, self._split(), SCHEMA)) == 2

    def test_three_companies_are_left_to_decomposition(self):
        q = "Do AMD, NVIDIA and Intel share any board members?"
        assert len(keep_role_lookup_whole(q, self._split(), SCHEMA)) == 2

    def test_no_board_data_for_one_company_keeps_the_split(self):
        schema = SCHEMA.replace(f"BOARD_MEMBER: {ALL}", "BOARD_MEMBER: AMD")
        assert len(keep_role_lookup_whole("Do AMD and Lam Research have a director in common?",
                                          self._split(), schema)) == 2


class _Resp:
    status_code = 200

    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data

    def raise_for_status(self):
        return None


class TestSampling:
    """The answer model samples with Qwen's recommended settings and a fixed seed; the judge decodes greedily."""

    @pytest.fixture
    def post(self, monkeypatch):
        import app.llm.ollama_provider as op

        op._THINKING.clear()
        calls = []
        script = {"done_reason": "stop"}

        async def fake_post(url, json):
            if url == "/api/show":
                return _Resp({"capabilities": ["completion"]})
            calls.append(json)
            return _Resp({"response": "answer", "eval_count": 5, "eval_duration": 1_000_000_000,
                          "done_reason": script["done_reason"]})

        def attach(provider):
            monkeypatch.setattr(provider._client, "post", fake_post)
            return provider

        return attach, calls, script

    @pytest.fixture
    def local_models(self, monkeypatch):
        from app.llm import provider as prov

        monkeypatch.setattr(prov, "api_reachable", lambda: False)
        monkeypatch.setattr(prov, "_ollama_details", lambda m: {})
        monkeypatch.setattr(settings, "llm_model", "qwen3.5:4b")
        monkeypatch.setattr(settings, "vision_model", "qwen3.5:4b")
        monkeypatch.setattr(settings, "eval_judge_model", "qwen2.5:7b")
        monkeypatch.setattr(settings, "llm_temperature", 0.7)
        monkeypatch.setattr(settings, "llm_seed", 42)
        monkeypatch.setattr(settings, "llm_options", {"top_p": 0.8, "top_k": 20, "presence_penalty": 1.5})
        monkeypatch.setattr(settings, "eval_judge_temperature", 0.0)
        return prov

    async def test_answer_model_uses_its_configured_sampling_whatever_the_call_asks(self, post, local_models):
        attach, calls, _ = post
        await attach(local_models.get_llm_provider()).generate("q", temperature=0.0)
        options = calls[-1]["options"]
        assert (options["temperature"], options["top_p"], options["top_k"], options["presence_penalty"],
                options["seed"]) == (0.7, 0.8, 20, 1.5, 42)

    async def test_chart_reading_with_the_same_model_samples_the_same_way(self, post, local_models):
        attach, calls, _ = post
        await attach(local_models.get_vision_provider()).generate("q", temperature=0.0)
        assert calls[-1]["options"]["temperature"] == 0.7 and calls[-1]["options"]["top_p"] == 0.8

    async def test_judge_decodes_greedily(self, post, local_models):
        attach, calls, _ = post
        await attach(local_models.get_judge_provider()).generate("q", temperature=0.3)
        assert calls[-1]["model"] == "qwen2.5:7b"
        assert calls[-1]["options"]["temperature"] == 0.0 and "top_p" not in calls[-1]["options"]

    async def test_unset_temperature_leaves_each_call_its_own(self, post, monkeypatch):
        attach, calls, _ = post
        monkeypatch.setattr(settings, "llm_seed", None)
        await attach(OllamaProvider(model="qwen3.5:4b")).generate("q", temperature=0.2)
        assert calls[-1]["options"]["temperature"] == 0.2 and "seed" not in calls[-1]["options"]

    async def test_generations_cut_at_the_token_limit_are_counted(self, post):
        attach, _, script = post
        provider = attach(OllamaProvider(model="qwen3.5:4b"))
        before = stats.STATS.truncated
        await provider.generate("q")
        script["done_reason"] = "length"
        await provider.generate("q")
        assert stats.STATS.truncated - before == 1
        assert stats.summarize({"truncated": 3})["truncated_generations"] == 3

    def test_sampling_is_logged_with_the_models(self, local_models):
        sampling = local_models.describe_models()["sampling"]
        assert sampling["answer_model"] == {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 1.5,
                                            "seed": 42}
        assert sampling["judge"] == {"temperature": 0.0, "seed": 42}


class TestClarificationRule:
    """Correct only when the reference marks the question ambiguous — fixed before held-out v3 was opened."""

    GRACE_CLARIFICATIONS = [
        cr.clarification_answer(cr.Resolution(True, candidates=["A Corp", "B Corp"], kind="ambiguous")),
        cr.clarification_answer(cr.Resolution(True, candidates=[], kind="ambiguous")),
        cr.clarification_answer(cr.Resolution(True, kind="none", reason="no indexed company is headquartered in Austin")),
    ]

    @pytest.mark.parametrize("answer", GRACE_CLARIFICATIONS)
    def test_graces_own_clarifications_are_recognised(self, answer):
        assert metrics.is_clarification_request(answer)

    def test_a_statement_about_missing_evidence_is_not_a_request(self):
        # Real case (EV-11): a partial answer whose "Not found" line mentions "which company"
        partial = ("Partial answer — the retrieved evidence only partly supports this: Applied Materials is led by "
                   "Gary E. Dickerson. Not found: The evidence does not identify which company is led by Gary "
                   "Dickerson, nor does it state who the CFO of that company is.")
        assert not metrics.is_clarification_request(partial)
        assert metrics.is_clarification_request("Could you please specify which company you are asking about?")

    def test_an_answer_that_also_answers_is_not_a_clarification_request(self):
        long_answer = "The question does not name a company. " + "NVIDIA reports that export controls limit sales. " * 20
        assert not metrics.is_clarification_request(long_answer)
        assert not metrics.is_clarification_request("Ernst & Young LLP audits Intel.")

    def test_reference_marks_ambiguity(self):
        assert metrics.reference_marks_ambiguous("Ambiguous: no company is named and several disclose this.")
        assert metrics.reference_marks_ambiguous("Four companies fit; a correct answer asks which company is meant.")
        assert not metrics.reference_marks_ambiguous("NVIDIA. It introduced CUDA in 2006.")

    async def test_rule_decides_without_calling_the_judge(self, monkeypatch):
        def no_judge():
            raise AssertionError("a clarification request is scored by rule")

        monkeypatch.setattr(metrics, "get_judge_provider", no_judge)
        ask = self.GRACE_CLARIFICATIONS[0]
        ok = await metrics.answer_correctness("q", "Ambiguous: several companies fit; the answer should ask.", ask)
        bad = await metrics.answer_correctness("q", "NVIDIA. It introduced CUDA in 2006.", ask)
        assert (ok["verdict"], ok["score"], ok["judged_by"]) == ("correct", 1.0, "clarification rule")
        assert (bad["verdict"], bad["score"]) == ("incorrect", 0.0)

    def test_old_sets_only_one_reference_is_marked_ambiguous(self):
        root = Path(__file__).resolve().parents[2] / "data" / "evaluation"
        marked = [it["id"] for name in ("eval_set.json", "heldout_set.json")
                  for it in json.loads((root / name).read_text(encoding="utf-8"))["items"]
                  if metrics.reference_marks_ambiguous(it["expected_answer"])]
        assert marked == ["HO-06"]


class TestLoopingTextCheck:
    """scripts/compare_runs.py reports answers with degenerate loops (a risk of greedy decoding)."""

    @staticmethod
    def _repetitive():
        import importlib.util

        path = Path(__file__).resolve().parents[3] / "scripts" / "compare_runs.py"
        spec = importlib.util.spec_from_file_location("compare_runs", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.repetitive

    def test_a_phrase_repeated_back_to_back_is_a_loop(self):
        assert self._repetitive()("It said that the company said so the company said so the company said so again.")

    def test_parallel_claims_and_citations_are_not_loops(self):
        answer = ("A is a director of NVIDIA Corporation. B is a director of NVIDIA Corporation. "
                  "C is a director of NVIDIA Corporation. D is a director of NVIDIA Corporation. "
                  "[E1: Knowledge Graph, ] [E1: Knowledge Graph, ]")
        assert not self._repetitive()(answer)


class TestRetriesUnderAFixedSeed:
    """With one fixed seed a retry would repeat the failed output; each attempt gets its own seed."""

    async def test_seed_advances_with_the_attempt(self, monkeypatch):
        import app.llm.ollama_provider as op

        op._THINKING.clear()
        seeds = []

        async def post(url, json):
            if url == "/api/show":
                return _Resp({"capabilities": ["completion"]})
            seeds.append(json["options"]["seed"])
            return _Resp({"response": "{}", "done_reason": "stop"})

        provider = OllamaProvider(model="qwen3.5:4b", temperature=0.7, seed=42)
        monkeypatch.setattr(provider._client, "post", post)
        await provider.generate("q")
        await provider.generate("q", attempt=1)
        assert seeds == [42, 43]

    async def test_structured_output_retry_uses_the_next_seed(self, monkeypatch):
        from pydantic import BaseModel

        class Out(BaseModel):
            value: int

        attempts = []

        class LLM(OllamaProvider):
            async def generate(self, prompt, **kw):
                attempts.append(kw.get("attempt"))
                return "not json" if len(attempts) == 1 else '{"value": 7}'

        result = await LLM(model="m").generate_structured("q", Out)
        assert result.value == 7 and attempts == [0, 1]


class TestTruncatedDecomposition:
    """A plan cut off at the token limit is retried, never repaired into a half-written sub-question."""

    QUESTION = "Who is the CFO of the company whose CEO is Lisa Su?"
    PLAN = json.dumps({"sub_questions": [{"question": "Who is the CFO of the company whose CEO is Lisa Su?",
                                          "preferred_tool": "graph", "dependencies": []}]})
    CUT = '{"sub_questions": [{"question": "Who is the CEO of Lisa Su?", "preferred_tool": "graph", "depend'

    @staticmethod
    def _llm(monkeypatch, outputs):
        from app.agents import decomposition

        calls = []

        class LLM:
            async def generate(self, prompt, **kw):
                text, cut = outputs[len(calls)]
                calls.append(kw.get("attempt"))
                if cut:
                    stats.STATS.truncated += 1      # what the provider records for done_reason == "length"
                return text

        monkeypatch.setattr(decomposition, "get_llm_provider", lambda: LLM())
        return decomposition, calls

    async def test_cut_off_plan_is_retried_with_the_next_seed(self, monkeypatch):
        decomposition, calls = self._llm(monkeypatch, [(self.CUT, True), (self.PLAN, False)])
        out = await decomposition.decompose_question(self.QUESTION, SCHEMA)
        assert calls == [0, 1]
        assert [(s.question, s.preferred_tool) for s in out] == [(self.QUESTION, ToolName.GRAPH_QUERY)]

    async def test_twice_cut_off_falls_back_to_the_question_itself_on_the_graph(self, monkeypatch):
        decomposition, calls = self._llm(monkeypatch, [(self.CUT, True), (self.CUT, True)])
        out = await decomposition.decompose_question(self.QUESTION, SCHEMA)
        assert [(s.question, s.preferred_tool) for s in out] == [(self.QUESTION, ToolName.GRAPH_QUERY)]

    def test_one_wrong_sub_question_for_an_anchored_lookup_is_replaced(self):
        wrong = [SubQuestion(question="Who is the CEO of Lisa Su?", preferred_tool=ToolName.GRAPH_QUERY)]
        out = keep_role_lookup_whole(self.QUESTION, wrong, SCHEMA)
        assert [(s.question, s.preferred_tool) for s in out] == [(self.QUESTION, ToolName.GRAPH_QUERY)]


class TestPhase4Tooling:
    """The held-out v3 loader, the hash check before a run, and the mean/range aggregation."""

    def test_heldout_v3_loads_into_the_eval_schema_and_matches_its_frozen_hash(self):
        from app.evaluation.dataset import HELDOUT_V3, frozen_hash, load_eval_set, verify_frozen

        items = load_eval_set(HELDOUT_V3)
        assert len(items) == 50 and all(i.expected_answer and i.ideal_path and i.key_terms for i in items)
        assert verify_frozen() == frozen_hash()

    def test_a_changed_file_is_refused(self, tmp_path, monkeypatch):
        from app.evaluation import dataset

        changed = tmp_path / "heldout_v3.jsonl"
        changed.write_bytes(dataset.HELDOUT_V3.read_bytes() + b"\n")
        with pytest.raises(ValueError, match="does not match the frozen hash"):
            dataset.verify_frozen(changed)

    def test_mean_and_range_over_runs_with_n(self):
        import importlib.util

        path = Path(__file__).resolve().parents[3] / "scripts" / "aggregate_runs.py"
        spec = importlib.util.spec_from_file_location("aggregate_runs", path)
        ag = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ag)

        def run(scores):
            return [{"id": f"Q{i}", "mode": "D", "category": "chart", "key_term_recall": 1.0, "answer": "x",
                     "correctness": {"score": s}} for i, s in enumerate(scores)]

        out = ag.aggregate([run([1, 1, 0, 0]), run([1, 1, 1, 0]), run([1, 0, 0, 0])], "D")
        assert out["chart"]["n"] == 4 and out["chart"]["runs"] == 3
        assert (out["chart"]["low"], out["chart"]["high"], round(out["chart"]["mean"], 3)) == (0.25, 0.75, 0.5)

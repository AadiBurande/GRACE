"""Metrics computed after the runs from saved records (scripts/custom_metrics.py, scripts/compute_ragas.py)."""

import asyncio
import importlib.util
from pathlib import Path

from app.evaluation import ragas_eval


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[3] / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


custom_metrics = _load("custom_metrics")
compute_ragas = _load("compute_ragas")


def _record(mode="D", score=1.0, weak=0, recovered=0, path="grace", tool_accuracy=1.0, escalations=()):
    return {
        "mode": mode, "mode_name": "full system", "correctness": {"score": score},
        "tool_selection_accuracy": tool_accuracy, "latency_s": 20.0, "answer_path": path,
        "escalation": {"weak_first_tool": weak, "recovered": recovered, "sub_questions": 1},
        "escalations": list(escalations), "llm_stats": {"generate_calls": 5},
        "tool_history": [{"sub_question_id": "SQ-1", "attempt": 1, "tool": "graph"}],
    }


class TestCustomMetrics:
    def test_catch_rate_is_pooled_over_runs(self):
        by_mode = {"D": {"run1": [_record(weak=2, recovered=1)], "run2": [_record(weak=2, recovered=0)]}}
        row = custom_metrics.overview(by_mode).splitlines()[2]
        cells = [c.strip() for c in row.split("|")]
        assert cells[7:10] == ["4", "1", "0.25"]

    def test_baseline_has_no_tool_or_escalation_figures(self):
        row = custom_metrics.overview({"A": {"run1": [_record(mode="A")]}}).splitlines()[2]
        assert row.count("—") == 6

    def test_escalations_are_grouped_by_route_and_counted_against_the_threshold(self):
        events = [{"from_tool": "vector", "to_tool": "graph", "old_confidence": 0.45, "new_confidence": 0.78},
                  {"from_tool": "vector", "to_tool": "graph", "old_confidence": 0.45, "new_confidence": 0.62}]
        table = custom_metrics.transitions({"D": {"run1": [_record(escalations=events)]}})
        assert "| D | vector → graph | 2 | 1 | 0.45 → 0.70 |" in table

    def test_answers_are_split_by_what_happened_to_their_evidence(self):
        records = [_record(score=1.0), _record(score=0.5, weak=1, recovered=1),
                   _record(score=0.0, weak=1, recovered=0), _record(score=0.0, weak=1, path="baseline_fallback")]
        lines = custom_metrics.by_outcome({"D": {"run1": records}}).splitlines()[2:]
        assert [line.split("|")[3].strip() for line in lines] == ["1", "1", "1", "1"]
        assert [line.split("|")[4].strip() for line in lines] == ["1.00", "0.50", "0.00", "0.00"]


class TestEvidenceKind:
    FIGURE = "company: ON Semiconductor, metric: Revenue, fiscal_year: 2025, value: $5,995.4 million"
    SUPPLIER = "1. company: Advanced Micro Devices, supplier: GlobalFoundries, fiscal_year: 2025"
    SEGMENTS = "1. comparison: Qorvo segments in fiscal 2026, largest first"
    TEXT = "As an integrated design manufacturer, the company: metric by metric, depends on leading-edge nodes."

    def test_a_figure_row_outranks_relationship_rows_and_text(self):
        assert custom_metrics.evidence_kind({"contexts": [self.TEXT, self.SUPPLIER, self.FIGURE]}) == "figures"

    def test_relationship_rows_and_their_summaries(self):
        assert custom_metrics.evidence_kind({"contexts": [self.SUPPLIER, self.TEXT]}) == "relationships"
        assert custom_metrics.evidence_kind({"contexts": [self.SEGMENTS]}) == "relationships"

    def test_text_that_merely_mentions_the_words_is_text(self):
        assert custom_metrics.evidence_kind({"contexts": [self.TEXT]}) == "text"

    def test_a_fallback_answer_is_its_own_kind_whatever_was_retrieved(self):
        assert custom_metrics.evidence_kind({"answer_path": "baseline_fallback", "contexts": [self.FIGURE]}) == "fallback"

    def test_table_sets_the_baseline_beside_the_same_questions(self):
        by_mode = {"A": {"run1": [{"id": "Q1", "mode": "A", "correctness": {"score": 0.5}}]},
                   "D": {"run1": [{"id": "Q1", "mode": "D", "correctness": {"score": 1.0}, "contexts": [self.FIGURE]}]}}
        assert "| D | figures from SEC XBRL | 1 | 1.00 | 0.50 |" in custom_metrics.by_evidence(by_mode)

    def test_no_table_when_no_graph_rows_were_saved(self):
        by_mode = {"D": {"run1": [{"id": "Q1", "mode": "D", "correctness": {"score": 1.0}, "contexts": [self.TEXT]}]}}
        assert custom_metrics.by_evidence(by_mode) == ""


class TestRagasSummary:
    def test_mean_over_runs_with_range_and_count(self):
        scores = {"run1": [{"mode": "A", "faithfulness": 0.4}, {"mode": "A", "faithfulness": None}],
                  "run2": [{"mode": "A", "faithfulness": 0.8}]}
        table = compute_ragas.summarise(scores, ["A", "D"])
        assert "| A | 2 | 3 | 0.60 (0.40–0.80), n=2 | — | — |" in table
        assert "| D |" not in table

    def test_answer_relevancy_is_the_similarity_of_the_generated_questions(self, monkeypatch):
        async def questions(answer, n=3):
            return ["What was revenue?"] if answer else []

        async def similarity(question, generated):
            return 0.9 if generated else None

        monkeypatch.setattr(ragas_eval, "generated_questions", questions)
        monkeypatch.setattr(ragas_eval, "question_similarity", similarity)
        assert asyncio.run(ragas_eval.answer_relevancy("q", "Revenue was $5 billion.")) == 0.9
        assert asyncio.run(ragas_eval.answer_relevancy("q", "")) is None

"""Deterministic evaluation metrics, the eval set, and ablation mode switching."""

from app.config.settings import settings
from app.evaluation.ablations import MODES, mode_settings
from app.evaluation.dataset import CORE_CATEGORIES, load_eval_set
from app.evaluation.metrics import (
    escalation_outcomes,
    first_choice_tools,
    key_term_recall,
    tool_selection_accuracy,
)
from app.evaluation.ragas_eval import _cosine

HISTORY = [
    {"sub_question_id": "SQ-1", "tool": "vector", "attempt": 1, "llm_confidence": 0.45},
    {"sub_question_id": "SQ-1", "tool": "graph", "attempt": 2, "llm_confidence": 0.92},
    {"sub_question_id": "SQ-2", "tool": "graph", "attempt": 1, "llm_confidence": 0.78},
    {"sub_question_id": "SQ-3", "tool": "vector", "attempt": 1, "llm_confidence": 0.28},
    {"sub_question_id": "SQ-3", "tool": "graph", "attempt": 2, "llm_confidence": 0.45},
]


class TestKeyTerms:
    def test_share_of_terms_present(self):
        assert key_term_recall("Lip-Bu Tan replaced interim co-CEO David Zinsner", ["Zinsner", "Holthaus", "Lip-Bu Tan"]) == 0.667

    def test_no_means_a_negative_answer(self):
        assert key_term_recall("There is no overlap between the boards.", ["no"]) == 1.0
        assert key_term_recall("They share Dawn Hudson.", ["no"]) == 0.0

    def test_ampersand_and_case(self):
        assert key_term_recall("audited by ERNST &amp; YOUNG LLP", ["Ernst & Young"]) == 1.0


class TestToolSelection:
    def test_first_choice_per_sub_question(self):
        assert first_choice_tools(HISTORY) == ["vector", "graph", "vector"]

    def test_accuracy_is_multiset_overlap_over_the_longer_list(self):
        assert tool_selection_accuracy(["graph", "vector"], ["graph", "vector"]) == 1.0
        assert tool_selection_accuracy(["vector"], ["graph", "vector"]) == 0.5
        assert tool_selection_accuracy(["vector", "vector", "vector"], ["graph"]) == 0.0
        assert tool_selection_accuracy([], ["graph"]) == 0.0


def test_escalation_catch_counts_recovered_weak_first_tools():
    scores = {"SQ-1": 0.92, "SQ-2": 0.78, "SQ-3": 0.45}
    assert escalation_outcomes(HISTORY, scores, threshold=0.70) == {
        "weak_first_tool": 2, "recovered": 1, "sub_questions": 3,
    }


def test_eval_set_is_valid_and_covers_every_category():
    items = load_eval_set()
    assert len(items) == 50
    assert {i.category for i in items} == set(CORE_CATEGORIES)
    assert len({i.id for i in items}) == 50
    assert all(i.expected_answer and i.ideal_path for i in items)


def test_mode_settings_apply_and_restore():
    before = (settings.max_escalations_per_sq, settings.temporal_graph)
    with mode_settings(MODES["B"]):
        assert settings.max_escalations_per_sq == 0
    with mode_settings(MODES["E"]):
        assert settings.temporal_graph is False
    assert (settings.max_escalations_per_sq, settings.temporal_graph) == before


def test_cosine():
    assert _cosine([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert _cosine([1.0, 0.0], [0.0, 1.0]) == 0.0

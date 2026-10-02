"""
Role wording: which leadership role a question asks about, however it is phrased.

Synonyms first, then a bare leadership verb, then embedding similarity to one
description per role (with "not a role" descriptions competing). No rule names
a particular question.
"""

import math

import pytest

from app.tools import leadership_query as lq
from app.tools import role_wording as rw

# The real embedding step (the unit-test conftest stubs it out for every other test)
REAL_EMBEDDING_ROLE = rw.embedding_role


class TestSynonyms:
    @pytest.mark.parametrize("question, key", [
        ("Who is the CFO of AMD?", "cfo"),
        ("Who is the finance chief at Texas Instruments?", "cfo"),
        ("Who is Intel's general counsel?", "general_counsel"),
        ("Who serves as chief legal officer at Lam Research?", "general_counsel"),
        ("Name the chief executive of Lam Research.", "ceo"),
        ("Who is the chairman of Texas Instruments?", "chair"),
        ("Who sits on Broadcom's board?", "board"),
        ("Who is the chief operating officer of KLA?", "coo"),
        ("List Qualcomm's executive officers.", "executives"),
    ])
    def test_listed_words(self, question, key):
        assert rw.match_role(question).key == key

    def test_ceo_on_the_board_is_a_board_question(self):
        assert rw.match_role("Is the CEO on NVIDIA's board?").key == "board"

    def test_bare_leadership_verb_means_the_leader(self):
        assert rw.match_role("Who heads KLA?").key == "ceo"
        assert rw.match_role("Who runs Lam Research?").key == "ceo"

    def test_a_function_after_the_verb_is_not_the_leader(self):
        # Left to the embedding step (off here): no guess
        assert rw.match_role("Who runs Qualcomm's finances?") is None


class TestEmbeddingStep:
    """The nearest description wins only if it is close and clearly closer than the runner-up."""

    @pytest.fixture
    def fake_embeddings(self, monkeypatch):
        # 2-d vectors: angle encodes meaning; descriptions spread around the circle
        angle = {"cfo": 0.0, "general_counsel": 1.0, "coo": 1.6, "cto": 2.2, "chair": 2.8, "ceo": 3.4,
                 "board": 4.0, "executives": 4.6}
        not_role = [5.0, 5.15, 5.3, 5.45, 5.6]
        questions = {"finances": 0.05, "audits": 5.0, "between": 0.5}

        def embed(texts):
            out = []
            for t in texts:
                role = next((r for r in rw.ROLES if r.description in t), None)
                if role is not None:
                    a = angle[role.key]
                elif any(n in t for n in rw.NOT_A_ROLE):
                    a = not_role[[n in t for n in rw.NOT_A_ROLE].index(True)]
                else:
                    a = next(v for k, v in questions.items() if k in t)
                out.append([math.cos(a), math.sin(a)])
            return out

        monkeypatch.setattr(rw, "_embed_sync", embed)
        monkeypatch.setattr(rw, "embedding_role", REAL_EMBEDDING_ROLE)
        REAL_EMBEDDING_ROLE.cache_clear()
        rw._prototype_vectors.cache_clear()
        yield
        REAL_EMBEDDING_ROLE.cache_clear()
        rw._prototype_vectors.cache_clear()

    def test_paraphrase_maps_to_the_nearest_role(self, fake_embeddings):
        assert rw.match_role("Who runs Qualcomm's finances?").key == "cfo"

    def test_nearest_not_a_role_description_means_no_role(self, fake_embeddings):
        assert rw.match_role("Who audits Intel's statements?") is None

    def test_too_close_to_call_means_no_role(self, fake_embeddings):
        # angle 0.5 sits between CFO (0.0) and General Counsel (1.0)
        assert rw.match_role("Who is between the two?") is None

    def test_only_person_lookups_are_embedded(self, fake_embeddings, monkeypatch):
        monkeypatch.setattr(rw, "_embed_sync", lambda texts: pytest.fail("embedded a non-person question"))
        assert rw.embedding_role("What was AMD's revenue?") is None


class TestTemplates:
    def test_general_counsel_filters_on_either_title_word(self):
        cypher = lq.leadership_cypher("Who is Intel's general counsel?")
        assert "r:HAS_EXECUTIVE" in cypher
        assert "(toLower(r.title) CONTAINS 'counsel' OR toLower(r.title) CONTAINS 'legal')" in cypher

    def test_board_chair_excludes_committee_chairs(self):
        cypher = lq.leadership_cypher("Who is the chairman of Texas Instruments?")
        assert "r:BOARD_MEMBER" in cypher and "CONTAINS 'chair'" in cypher
        assert "NOT toLower(r.title) CONTAINS 'committee'" in cypher

    def test_cfo_template_unchanged(self):
        cypher = lq.leadership_cypher("Who is the CFO of AMD?")
        assert "(toLower(r.title) CONTAINS 'financial')" in cypher

    def test_paraphrased_cfo_reaches_the_graph_routing(self, monkeypatch):
        from app.agents.decomposition import _needed_relationships

        monkeypatch.setattr(rw, "embedding_role", lambda q: "cfo" if "finances" in q else None)
        assert "HAS_EXECUTIVE" in _needed_relationships("Who runs Qualcomm's finances?")
        assert lq.detect_intent("Who runs Qualcomm's finances?").title_filter == "financial"

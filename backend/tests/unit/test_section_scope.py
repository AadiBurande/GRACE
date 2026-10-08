"""The planner names the 10-K sections a text sub-question is searched in first (app/agents/section_scope.py)."""

from app.agents.decomposition import scope_by_section
from app.agents.section_scope import sections_for
from app.config.settings import settings
from app.models.retrieval import SubQuestion, ToolName
from app.tools.vector_search_tool import _build_where_filter


def test_topics_map_to_the_sections_that_cover_them():
    assert sections_for("What risks does NVIDIA describe around export controls?") == ["Item 1A"]
    assert sections_for("What products does Microchip sell?") == ["Item 1", "Item 7"]
    assert sections_for("What is Lam Research's innovation strategy?") == ["Item 1", "Item 7"]
    assert sections_for("Why did Broadcom's revenue grow in fiscal 2025?") == ["Item 7", "Item 8"]
    assert sections_for("What is KLA's revenue recognition policy?") == ["Item 7", "Item 8"]
    assert sections_for("How does Entegris account for goodwill?") == ["Item 8", "Item 7"]


def test_several_topics_combine_and_other_questions_are_not_scoped():
    assert sections_for("What supply chain risks does AMD face?") == ["Item 1A", "Item 1", "Item 7"]
    assert sections_for("Who chairs the audit committee?") == []
    assert sections_for("When is the annual meeting?") == []


def test_planner_scopes_only_text_sub_questions(monkeypatch):
    text = SubQuestion(question="What products does Microchip sell?", preferred_tool=ToolName.VECTOR_SEARCH)
    graph = SubQuestion(question="What products does Microchip sell?", preferred_tool=ToolName.GRAPH_QUERY)
    plain = SubQuestion(question="When is the annual meeting?", preferred_tool=ToolName.VECTOR_SEARCH)
    scope_by_section([text, graph, plain])
    assert text.sections == ["Item 1", "Item 7"] and graph.sections == [] and plain.sections == []

    monkeypatch.setattr(settings, "retrieval_section_scope", False)
    off = SubQuestion(question="What products does Microchip sell?", preferred_tool=ToolName.VECTOR_SEARCH)
    assert scope_by_section([off])[0].sections == []


def test_scoped_query_filters_on_the_section_group():
    where = _build_where_filter(matched_doc_ids=["DOC-MCHP-10-K-2026"], section_groups=["Item 1", "Item 7"])
    assert where == {"$and": [{"document_id": {"$eq": "DOC-MCHP-10-K-2026"}},
                              {"section_group": {"$in": ["Item 1", "Item 7"]}}]}
    assert _build_where_filter(section_groups=None) is None

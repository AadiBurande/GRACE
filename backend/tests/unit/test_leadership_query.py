"""
Deterministic leadership Cypher, schema routing to the graph, and Cypher repair.

Each case is a real failure from a live demo run: an Applied Materials CEO
question answered with Cypher about NVIDIA, "who was Intel's CEO then and now"
sent to text search, and Cypher using an unbound relationship variable.
"""

from app.agents.decomposition import ground_in_schema
from app.config.settings import settings
from app.graph.leadership import ground_people
from app.models.retrieval import SubQuestion, ToolName
from app.tools.graph_query_tool import _bind_unbound_relationship, validate_cypher
from app.tools.leadership_query import companies_in, detect_intent, leadership_cypher

SCHEMA = "Relationship Types: HAS_CEO, BOARD_MEMBER, HAS_EXECUTIVE, SUPPLIES"


class TestCompanyDetection:
    def test_names_and_tickers_in_order_of_mention(self):
        assert companies_in("Who is the CEO of Applied Materials?") == ["AMAT"]
        assert companies_in("Do NVIDIA and Intel share directors?") == ["NVDA", "INTC"]
        assert companies_in("Compare AMD with Texas Instruments") == ["AMD", "TXN"]

    def test_lower_case_words_are_not_tickers(self):
        assert companies_in("How much memory (mu) do models need?") == []


class TestTemplates:
    def test_current_ceo_uses_the_asked_company_and_open_edges(self):
        cypher = leadership_cypher("Who is the CEO of Applied Materials?")
        assert "['AMAT']" in cypher and "HAS_CEO" in cypher and "r.valid_to IS NULL" in cypher
        assert "nvidia" not in cypher.lower()
        validate_cypher(cypher)

    def test_then_and_now_returns_the_full_history(self):
        intent = detect_intent("Who was CEO of Intel in the earlier filing, and who is CEO now?")
        assert intent.rel_type == "HAS_CEO" and intent.history
        cypher = leadership_cypher("Who was CEO of Intel in the earlier filing, and who is CEO now?")
        assert "r.valid_to IS NULL" not in cypher and "ORDER BY" in cypher

    def test_board_overlap_between_two_companies(self):
        cypher = leadership_cypher("Is there any overlap between the board members of NVIDIA and Intel?")
        assert "'NVDA'" in cypher and "'INTC'" in cypher and "shared_director" in cypher

    def test_cfo_filters_executive_titles(self):
        cypher = leadership_cypher("Who is Broadcom's CFO?")
        assert "HAS_EXECUTIVE" in cypher and "financial" in cypher

    def test_non_leadership_or_unknown_company_falls_back_to_the_llm(self):
        assert leadership_cypher("What supply chain risks does NVIDIA disclose?") is None
        assert leadership_cypher("Who is the CEO of Acme Widgets?") is None

    def test_no_temporal_ablation_treats_the_graph_as_timeless(self, monkeypatch):
        monkeypatch.setattr(settings, "temporal_graph", False)
        cypher = leadership_cypher("Who is the CEO of Intel?")
        assert "valid_to" not in cypher and "valid_from" not in cypher


class TestRoutingToGraph:
    def test_who_lookup_sent_to_vector_is_routed_to_the_graph(self):
        sq = SubQuestion(question="Who was CEO of Intel in the earlier filing, and who is CEO now?",
                         preferred_tool=ToolName.VECTOR_SEARCH)
        assert ground_in_schema([sq], SCHEMA)[0].preferred_tool == ToolName.GRAPH_QUERY

    def test_narrative_questions_stay_with_vector(self):
        sq = SubQuestion(question="How does NVIDIA describe its board's oversight of risk?",
                         preferred_tool=ToolName.VECTOR_SEARCH)
        assert ground_in_schema([sq], SCHEMA)[0].preferred_tool == ToolName.VECTOR_SEARCH

    def test_no_routing_to_graph_without_the_relationship(self):
        sq = SubQuestion(question="Who is the CEO of Intel?", preferred_tool=ToolName.VECTOR_SEARCH)
        schema = "Relationship Types: SUPPLIES"
        assert ground_in_schema([sq], schema)[0].preferred_tool == ToolName.VECTOR_SEARCH


class TestCypherRepair:
    def test_unbound_relationship_variable_is_bound(self):
        cypher = (
            "MATCH (c:Company) WHERE toLower(c.name) CONTAINS 'intel'\n"
            "MATCH (c)-[:HAS_CEO]->(p:Person)\nRETURN p.name, r.valid_from LIMIT 5"
        )
        assert "-[r:HAS_CEO]->" in _bind_unbound_relationship(cypher)

    def test_bound_or_ambiguous_patterns_are_left_alone(self):
        bound = "MATCH (c)-[r:HAS_CEO]->(p) RETURN r.valid_from LIMIT 5"
        assert _bind_unbound_relationship(bound) == bound
        ambiguous = "MATCH (a)-[:X]->(b)-[:Y]->(c) RETURN r.valid_from LIMIT 5"
        assert _bind_unbound_relationship(ambiguous) == ambiguous


class TestLeakGuards:
    """Real case: an Applied Materials question decomposed into the prompt's NVIDIA examples."""

    def test_sub_questions_about_an_unasked_company_are_dropped(self):
        from app.agents.decomposition import drop_leaked_sub_questions

        sqs = [
            SubQuestion(question="Who is the CEO of NVIDIA Corporation?", preferred_tool=ToolName.GRAPH_QUERY),
            SubQuestion(question="What risk factors does NVIDIA report regarding competition?", preferred_tool=ToolName.VECTOR_SEARCH),
        ]
        kept = drop_leaked_sub_questions("Who is the CEO of Applied Materials?", sqs)
        assert [sq.question for sq in kept] == ["Who is the CEO of Applied Materials?"]

    def test_legitimate_sub_questions_and_placeholders(self):
        from app.agents.decomposition import drop_leaked_sub_questions

        sqs = [
            SubQuestion(question="Who is the CEO of Intel?", preferred_tool=ToolName.GRAPH_QUERY),
            SubQuestion(question="What does <Company> disclose about tariffs?", preferred_tool=ToolName.VECTOR_SEARCH),
        ]
        kept = drop_leaked_sub_questions("Who leads Intel and what does it say about tariffs?", sqs)
        assert [sq.question for sq in kept] == ["Who is the CEO of Intel?"]

    def test_cypher_about_another_company_is_refused(self):
        from app.tools.graph_query_tool import _cypher_company_leak

        leaked = "MATCH (c:Company) WHERE toLower(c.name) CONTAINS 'nvidia' MATCH (c)-[r:SUPPLIES]->(p) RETURN p LIMIT 5"
        assert _cypher_company_leak("Who supplies Applied Materials?", leaked) == "NVDA"
        ok = "MATCH (c:Company) WHERE toLower(c.name) CONTAINS 'applied materials' RETURN c LIMIT 5"
        assert _cypher_company_leak("Who supplies Applied Materials?", ok) is None
        assert _cypher_company_leak("Who supplies it?", "MATCH (c {name: '<company>'}) RETURN c LIMIT 1")


def test_signature_line_is_not_a_directorship():
    # Real case: NVIDIA proxy — the corporate secretary signs "By Order of the Board of Directors"
    text = "By Order of the Board of Directors Timothy S. Teter Secretary 2788 San Tomas Expressway"
    people = [{"name": "Timothy S. Teter", "roles": ["director"], "title": "Secretary"}]
    assert ground_people(people, text) == []


def test_short_names_are_companies_but_ordinary_words_are_not():
    assert companies_in("Which directors sit on the boards of both Cadence and Lam Research?") == ["CDNS", "LRCX"]
    assert companies_in("Does Lam's board share anyone with onsemi or TI?") == ["LRCX", "ON", "TXN"]
    assert companies_in("We ship on a steady cadence.") == []
    # two companies named: the lookup is for people who serve at both
    assert detect_intent("Which directors sit on the boards of both Cadence and Lam Research?").tickers == ["CDNS", "LRCX"]

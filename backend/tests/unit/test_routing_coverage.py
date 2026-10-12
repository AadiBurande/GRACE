"""
Routing fixes from evaluation run 20260930T130405Z.

The run showed the graph chosen first for 60 of 76 sub-questions: auditor and
revenue questions stayed on the graph because AUDITED_BY / REPORTED_REVENUE
exist in the schema — for only three companies, attached to non-canonical
nodes. Person-anchored multi-hop questions ("the company led by Timothy
Archer") had no template, "CEOs" missed the CEO template, and an empty board
overlap scored 0.1 although "no overlap" was the right answer.
"""

from app.agents.decomposition import ground_in_schema, schema_relationship_coverage
from app.config.settings import settings
from app.graph.leadership import FilingSnapshot, build_snapshot, officers_named_in_text
from app.graph.temporal import replay
from app.models.retrieval import SubQuestion, ToolName
from app.tools.leadership_query import detect_intent, leadership_cypher, person_anchor

ALL = "AMAT, AMD, AVGO, INTC, KLAC, LRCX, MU, NVDA, QCOM, TXN"
SCHEMA = (
    "=== LIVE KNOWLEDGE GRAPH SCHEMA ===\n\n"
    "Node Labels: Company, Person\n"
    "Relationship Types: HAS_CEO, BOARD_MEMBER, HAS_EXECUTIVE, AUDITED_BY, REPORTED_REVENUE, HAS_SUPPLIER\n\n"
    "Relationship Coverage (companies with data):\n"
    f"  HAS_CEO: {ALL}\n  BOARD_MEMBER: {ALL}\n  HAS_EXECUTIVE: {ALL}\n"
    "  AUDITED_BY: (none)\n  REPORTED_REVENUE: (none)\n  HAS_SUPPLIER: NVDA\n\n"
    "=== END SCHEMA ==="
)


def _route(q: str, tool: ToolName = ToolName.GRAPH_QUERY, schema: str = SCHEMA) -> ToolName:
    return ground_in_schema([SubQuestion(question=q, preferred_tool=tool)], schema)[0].preferred_tool


class TestCoverageGrounding:
    def test_parses_coverage(self):
        cov = schema_relationship_coverage(SCHEMA)
        assert cov["AUDITED_BY"] == set() and cov["HAS_SUPPLIER"] == {"NVDA"} and "MU" in cov["HAS_CEO"]
        assert schema_relationship_coverage("Relationship Types: HAS_CEO") is None

    def test_relationship_without_data_for_the_company_goes_to_text(self):
        assert _route("Which audit firm audits Applied Materials?") == ToolName.VECTOR_SEARCH
        assert _route("What was Intel's reported revenue in 2025?") == ToolName.VECTOR_SEARCH
        assert _route("Which foundries does AMD rely on?") == ToolName.VECTOR_SEARCH

    def test_relationship_with_data_for_the_company_stays_on_the_graph(self):
        assert _route("Which foundries supply NVIDIA?") == ToolName.GRAPH_QUERY
        assert _route("Who is the CEO of Texas Instruments?") == ToolName.GRAPH_QUERY

    def test_no_graph_topic_goes_to_text(self):
        assert _route("Which major software company did Broadcom buy in November 2023?") == ToolName.VECTOR_SEARCH

    def test_person_anchored_and_overlap_lookups_go_to_the_graph(self):
        assert _route("Which company does Sanjay Mehrotra lead?", ToolName.VECTOR_SEARCH) == ToolName.GRAPH_QUERY
        assert _route("Is there any overlap between the board members of NVIDIA and Intel?",
                      ToolName.VECTOR_SEARCH) == ToolName.GRAPH_QUERY

    def test_without_coverage_block_the_schema_alone_decides(self):
        schema = "Relationship Types: HAS_CEO, AUDITED_BY"
        assert _route("Which audit firm audits Applied Materials?", schema=schema) == ToolName.GRAPH_QUERY


class TestPersonAnchors:
    def test_anchor_names(self):
        assert person_anchor("Who is the CFO of the company led by Timothy Archer?").group("name") == "Timothy Archer"
        assert person_anchor("Which company does Sanjay Mehrotra lead?").group("name") == "Sanjay Mehrotra"
        assert person_anchor("Who is the CEO of Lam Research?") is None

    def test_asked_role_is_outside_the_anchor_clause(self):
        i = detect_intent("Who is the CEO of the company where Colette Kress is CFO?")
        assert (i.anchor_name, i.rel_type, i.title_filter) == ("Colette Kress", "HAS_CEO", "")
        i = detect_intent("Who is the CFO of the company whose CEO is Lisa Su?")
        assert (i.anchor_name, i.rel_type, i.title_filter) == ("Lisa Su", "HAS_EXECUTIVE", "financial")
        assert detect_intent("Which company does Sanjay Mehrotra lead?").company_only

    def test_anchored_cypher_matches_name_tokens_and_current_edges(self):
        c = leadership_cypher("Who is the CFO of the company led by Timothy Archer?")
        assert "CONTAINS 'timothy'" in c and "CONTAINS 'archer'" in c
        assert "a.valid_to IS NULL" in c and "OPTIONAL MATCH (c)-[r:HAS_EXECUTIVE]" in c
        assert "'financial'" in c


class TestTemplates:
    def test_plural_and_co_ceos(self):
        assert detect_intent("Who are the CEOs of AMD?").rel_type == "HAS_CEO"
        assert detect_intent("Who were Intel's interim co-CEOs before Lip-Bu Tan?").history

    def test_overlap_always_returns_a_row(self):
        c = leadership_cypher("Do AMD and Intel have any board members in common?")
        assert "OPTIONAL MATCH" in c and "shared_count" in c and "company_b_directors" in c

    def test_joined_and_left(self, monkeypatch):
        monkeypatch.setattr(settings, "temporal_graph", True)
        joined = leadership_cypher("Which directors joined AMD according to its 2026 proxy statement?")
        assert "first_snapshot" in joined and "ORDER BY joined DESC" in joined
        left = leadership_cypher("Which long-serving NVIDIA director is no longer on the board?")
        assert "r.valid_to IS NOT NULL" in left

    def test_joined_without_temporal_graph_is_a_plain_listing(self, monkeypatch):
        monkeypatch.setattr(settings, "temporal_graph", False)
        c = leadership_cypher("Which directors joined AMD according to its 2026 proxy statement?")
        assert "valid_from" not in c and "valid_to" not in c


class TestExtractionMissIsNotADeparture:
    SIGNATURE = ("February 3, 2026 ADVANCED MICRO DEVICES, INC. By: /s/ Jean Hu Jean Hu Executive Vice "
                 "President, Chief Financial Officer and Treasurer Pursuant to the requirements of the Act")

    def test_signature_page_still_names_the_officer(self):
        assert officers_named_in_text(["Jean Hu", "Devinder Kumar"], self.SIGNATURE) == ["Jean Hu"]

    def test_departure_cue_nearby_does_not_count(self):
        text = "Pat Gelsinger, our former Chief Executive Officer, retired from the company."
        assert officers_named_in_text(["Pat Gelsinger"], text) == []

    def test_replay_keeps_the_still_named_executive_open(self):
        first = FilingSnapshot("DOC-AMD-10-K-2025", "AMD", "10-K", "2025-02-05",
                               ceo=["Lisa T. Su"], executives=["Jean Hu", "Philip M. Carter"])
        second = FilingSnapshot("DOC-AMD-10-K-2026", "AMD", "10-K", "2026-02-04",
                                ceo=["Lisa T. Su"], executives=["Philip M. Carter", "Mark Papermaster"],
                                executives_still_named=["Jean Hu"])
        timeline = replay([first, second])
        hu = [e for e in timeline.edges if e.person_name == "Jean Hu"]
        assert len(hu) == 1 and hu[0].is_open and "DOC-AMD-10-K-2026" in hu[0].confirmed_by

    def test_without_the_text_evidence_the_edge_closes(self):
        first = FilingSnapshot("D1", "AMD", "10-K", "2025-02-05", ceo=["Lisa T. Su"],
                               executives=["Jean Hu", "Philip M. Carter"])
        second = FilingSnapshot("D2", "AMD", "10-K", "2026-02-04", ceo=["Lisa T. Su"],
                                executives=["Philip M. Carter", "Mark Papermaster"])
        hu = [e for e in replay([first, second]).edges if e.person_name == "Jean Hu"]
        assert hu[0].valid_to == "2026-02-04"


def test_staff_officer_in_a_proxy_is_not_a_director():
    people = {"c1": [
        {"name": "Timothy S. Teter", "roles": ["director"], "title": "EVP, General Counsel and Secretary"},
        {"name": "Robert K. Burgess", "roles": ["director"], "title": "Director"},
        {"name": "Jen-Hsun Huang", "roles": ["ceo", "director"], "title": "President and Chief Executive Officer"},
    ]}
    snap = build_snapshot(people, "DOC-NVDA-DEF14A-2025", "NVDA", "DEF-14A", "2025-05-13")
    assert "Robert K. Burgess" in snap.directors and "Jen-Hsun Huang" in snap.directors
    assert "Timothy S. Teter" not in snap.directors


async def test_follow_up_graph_question_takes_the_company_from_the_prior_finding(monkeypatch):
    import app.tools.graph_query_tool as gq

    seen = []

    async def execute_read(cypher, *a, **k):
        seen.append(cypher)
        return [{"company": "Advanced Micro Devices", "person": "Jean Hu", "title": "CFO"}]

    monkeypatch.setattr(gq.neo4j_client, "execute_read", execute_read)
    await gq.run_graph_query(
        "Who is the CFO of the company identified in the previous sub-question?",
        context="[Prior finding]: company: Advanced Micro Devices, ticker: AMD, anchor_person: Lisa T. Su",
        schema_text=SCHEMA,
    )
    assert seen and "'AMD'" in seen[0] and "'financial'" in seen[0]


class TestPersonAnchoredWhole:
    def _split(self):
        return [
            SubQuestion(question="Who is the CEO of the company led by Timothy Archer?", preferred_tool=ToolName.GRAPH_QUERY),
            SubQuestion(question="What is the CFO of the company whose CEO is the person identified in the previous "
                                 "sub-question?", preferred_tool=ToolName.GRAPH_QUERY),
        ]

    def test_single_clause_anchored_question_stays_whole(self):
        from app.agents.decomposition import keep_person_anchored_whole
        q = "Who is the CFO of the company led by Timothy Archer?"
        sqs = keep_person_anchored_whole(q, self._split(), SCHEMA)
        assert [(s.question, s.preferred_tool) for s in sqs] == [(q, ToolName.GRAPH_QUERY)]

    def test_multi_clause_or_no_schema_keeps_the_split(self):
        from app.agents.decomposition import keep_person_anchored_whole
        q = "Who is the CFO of the company led by Timothy Archer, and what risks does it disclose?"
        assert len(keep_person_anchored_whole(q, self._split(), SCHEMA)) == 2
        q = "Who is the CFO of the company led by Timothy Archer?"
        assert len(keep_person_anchored_whole(q, self._split(), "schema unavailable")) == 2


class TestRoleLookupWhole:
    """A reworded role is read from the question itself; the model's rewrite would lose it."""

    def test_reworded_role_question_stays_whole_on_the_graph(self, monkeypatch):
        from app.agents.decomposition import keep_role_lookup_whole
        from app.tools import role_wording

        monkeypatch.setattr(role_wording, "embedding_role", lambda q: "cfo" if "finances" in q else None)
        q = "Who runs Qualcomm's finances?"
        rewritten = [SubQuestion(question="Who is the CEO of Qualcomm?", preferred_tool=ToolName.GRAPH_QUERY),
                     SubQuestion(question="What does Qualcomm disclose about its finances?",
                                 preferred_tool=ToolName.VECTOR_SEARCH)]
        assert [(s.question, s.preferred_tool) for s in keep_role_lookup_whole(q, rewritten, SCHEMA)] == [
            (q, ToolName.GRAPH_QUERY)]

    def test_why_and_how_questions_about_a_leader_are_left_to_decomposition(self):
        from app.agents.decomposition import keep_role_lookup_whole
        split = [SubQuestion(question="a", preferred_tool=ToolName.GRAPH_QUERY),
                 SubQuestion(question="b", preferred_tool=ToolName.VECTOR_SEARCH)]
        assert len(keep_role_lookup_whole("Why does AMD's CEO emphasize chiplets?", split, SCHEMA)) == 2

    def test_no_graph_coverage_for_the_company_keeps_the_split(self):
        from app.agents.decomposition import keep_role_lookup_whole
        schema = SCHEMA.replace(f"HAS_EXECUTIVE: {ALL}", "HAS_EXECUTIVE: NVDA")
        split = [SubQuestion(question="a", preferred_tool=ToolName.VECTOR_SEARCH),
                 SubQuestion(question="b", preferred_tool=ToolName.VECTOR_SEARCH)]
        assert len(keep_role_lookup_whole("Who is the CFO of AMD?", split, schema)) == 2


class TestTopicLeak:
    def test_prompt_example_copied_for_an_unrelated_question_is_dropped(self):
        from app.agents.decomposition import drop_leaked_sub_questions
        q = "Which indices does NVIDIA's stock performance graph compare its common stock against?"
        leaked = [
            SubQuestion(question="What does NVIDIA's 10-K disclose about supply chain concentration risk and "
                                 "dependence on specific suppliers and foundries?", preferred_tool=ToolName.VECTOR_SEARCH),
            SubQuestion(question="What does NVIDIA's 10-K disclose about geographic concentration risk for its "
                                 "supply chain?", preferred_tool=ToolName.VECTOR_SEARCH),
        ]
        assert [s.question for s in drop_leaked_sub_questions(q, leaked)] == [q]

    def test_real_decompositions_survive(self):
        from app.agents.decomposition import drop_leaked_sub_questions
        q = "Which company does Sanjay Mehrotra lead, and who is that company's CFO?"
        sqs = [
            SubQuestion(question="Which company does Sanjay Mehrotra lead?", preferred_tool=ToolName.GRAPH_QUERY),
            SubQuestion(question="Who is the CFO of the company identified in the previous sub-question?",
                        preferred_tool=ToolName.GRAPH_QUERY),
        ]
        assert len(drop_leaked_sub_questions(q, sqs)) == 2
        q = "Who is AMD's CEO, and which third-party foundries does AMD rely on for wafers?"
        sqs = [
            SubQuestion(question="Who is AMD's CEO?", preferred_tool=ToolName.GRAPH_QUERY),
            SubQuestion(question="Which third-party foundries does AMD rely on?", preferred_tool=ToolName.VECTOR_SEARCH),
        ]
        assert len(drop_leaked_sub_questions(q, sqs)) == 2

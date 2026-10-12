"""Relationship questions answered with fixed queries (app/tools/relationship_lookup.py, fact_lookup.py)."""

from app.agents.decomposition import ground_in_schema, keep_fact_lookup_whole
from app.agents.synthesis import build_evidence_registry
from app.models.retrieval import SubQuestion, ToolName, ToolResult
from app.tools import relationship_lookup as rl
from app.tools.fact_lookup import detect_fact_intent, fact_query, fact_records

SCHEMA = """Relationship Types: HAS_CEO, BOARD_MEMBER, REPORTED_METRIC, HAS_SEGMENT, HAS_CUSTOMER, HAS_SUPPLIER, COMPETES_WITH
Relationship Coverage (companies with data):
  REPORTED_METRIC: AMD, NVDA, QRVO
  HAS_SEGMENT: AMD, NVDA
  HAS_CUSTOMER: NVDA, QRVO
  HAS_SUPPLIER: NVDA
  COMPETES_WITH: AMD, NVDA
"""


def _intent(question):
    return detect_fact_intent(question)


def test_the_wording_says_which_relationship():
    assert rl.detect_relation("Who are NVIDIA's main competitors?") == rl.COMPETITOR
    assert rl.detect_relation("Which foundries manufacture AMD's wafers?") == rl.SUPPLIER
    assert rl.detect_relation("Who is Qorvo's largest customer?") == rl.CUSTOMER
    assert rl.detect_relation("How much revenue did each AMD segment report?") == rl.SEGMENT
    assert rl.detect_relation("How much revenue did Micron get from DRAM products?") == rl.PRODUCT
    assert rl.detect_relation("What are NVIDIA's main products?") is None           # a description: the filing text
    assert rl.detect_relation("Who is the CEO of NVIDIA?") is None


def test_relationship_intents_and_their_queries():
    intent = _intent("How did the revenue of AMD's segments change from fiscal 2024 to 2025?")
    assert (intent.kind, intent.relation, intent.tickers, intent.years, intent.growth) == (
        "relationship", "segment", ["AMD"], [2024, 2025], True)
    assert intent.rel_type == "HAS_SEGMENT"
    query, params = fact_query(intent)
    assert "[r:HAS_SEGMENT]" in query and "c.ticker IN $tickers" in query and params == {"tickers": ["AMD"]}

    both = _intent("Which competitors do both NVIDIA and AMD name?")
    assert both.relation == "competitor" and both.tickers == ["NVDA", "AMD"] and both.both and not both.reverse

    reverse = _intent("Which companies name Intel as a competitor?")
    assert reverse.reverse and reverse.tickers == ["INTC"]
    query, params = fact_query(reverse)
    assert "t.ticker IN $tickers OR t.id IN $org_ids" in query and params["tickers"] == ["INTC"]


def test_other_questions_keep_their_own_lookup():
    assert _intent("What was NVIDIA's revenue in fiscal 2026?").kind == "financial"
    assert _intent("Who audits AMD?").kind == "auditor"
    # a segment's margin is not stored: no lookup at all (the filing text answers it)
    assert _intent("What was the operating margin of AMD's Data Center segment?") is None
    assert _intent("How much did NVIDIA spend on R&D as a share of revenue?").kind == "financial"


ROWS = [
    {"ticker": "AMD", "company": "Advanced Micro Devices", "name": name, "target_ticker": None, "props": {
        "fiscal_year": year, "period_start": f"{year - 1}-12-29", "period_end": f"{year}-12-27", "value": value,
        "share_of_revenue_pct": share, "segments_sum_to_revenue": True, "source": "inline XBRL",
        "xbrl_tag": "us-gaap:Revenues", "xbrl_member": f"amd:{name.replace(' ', '')}Member",
        "accession_number": "0000002488-26-000018", "source_document_id": "DOC-AMD-10-K-2026"}}
    for name, year, value, share in (("Data Center", 2025, 16_635e6, 48.0), ("Client and Gaming", 2025, 14_550e6, 42.0),
                                     ("Embedded", 2025, 3_454e6, 10.0), ("Data Center", 2024, 12_579e6, 48.8))
]


def test_segment_rows_carry_figures_formatted_in_code():
    intent = _intent("How did the revenue of AMD's segments change from the prior year?")
    records = fact_records(ROWS, intent)
    first = records[1]                      # the summary line comes first
    assert first["segment"] == "Data Center" and first["revenue"] == "$16,635.0 million ($16.64 billion)"
    assert first["share_of_total_revenue"] == "48.0%" and first["fiscal_year"] == 2025
    assert first["change_from_prior_year"] == "+32.2% (from $12,579.0 million ($12.58 billion) in fiscal 2024)"
    assert first["source"] == ("inline XBRL us-gaap:Revenues, member amd:DataCenterMember, in Form 10-K accession "
                               "0000002488-26-000018")
    assert first["source_document_id"] == "DOC-AMD-10-K-2026" and first["period"] == "2024-12-29 to 2025-12-27"
    summary = records[0]["comparison"]
    assert summary.startswith("Advanced Micro Devices segments in fiscal 2025, largest first — Data Center $16,635.0 million")
    # asked without "change": the latest year only
    latest = fact_records(ROWS, _intent("What are AMD's segments?"))
    assert [r["fiscal_year"] for r in latest if "segment" in r] == [2025, 2025, 2025]


def _named(company, ticker, name, target=None, **props):
    return {"ticker": ticker, "company": company, "name": name, "target_ticker": target, "props": {
        "fiscal_year": 2026, "period_start": "2025-01-27", "period_end": "2026-01-25", "source": "filing text",
        "section": "Item 1 Business", "accession_number": "0001", "source_document_id": f"DOC-{ticker}-10-K-2026",
        "quote": f"Our competitors include {name}.", **props}}


def test_what_two_companies_have_in_common_is_worked_out_in_code():
    rows = [_named("NVIDIA Corporation", "NVDA", "Intel Corporation", "INTC"), _named("NVIDIA Corporation", "NVDA", "Huawei"),
            _named("Advanced Micro Devices", "AMD", "Intel Corporation", "INTC"), _named("Advanced Micro Devices", "AMD", "Arm")]
    records = fact_records(rows, _intent("Which competitors do both NVIDIA and AMD name?"))
    assert records[0] == {"comparison": "named as a competitor by all of NVIDIA Corporation, Advanced Micro Devices: "
                                        "Intel Corporation"}
    intel = next(r for r in records if r.get("competitor") == "Intel Corporation")
    assert intel["in_corpus_as"] == "INTC" and intel["filing_says"] == "Our competitors include Intel Corporation."
    assert intel["source"] == "Item 1 Business of Form 10-K accession 0001"


def test_a_customer_share_says_what_it_is_a_share_of_and_whether_the_customer_is_named():
    rows = [_named("Qorvo", "QRVO", "Apple", percent=50.0, of="revenue", confirmed_by_xbrl=True, xbrl_member="qrvo:AppleMember"),
            _named("Qorvo", "QRVO", "Customer B (not named in the filing)", percent=11.0, of="accounts receivable", named=False)]
    records = fact_records(rows, _intent("Who are Qorvo's largest customers?"))
    assert records[0] == {"comparison": "Qorvo customers by share of revenue in fiscal 2026 — Apple 50%"}
    assert records[1]["customer"] == "Apple" and records[1]["share"] == "50% of revenue"
    assert records[1]["source"].endswith("share also tagged in XBRL (qrvo:AppleMember)")
    assert records[2]["share"] == "11% of accounts receivable" and records[2]["note"] == "the filing does not name this customer"


def test_planner_sends_relationship_questions_to_the_graph_only_where_it_has_them():
    def routed(question, tool=ToolName.VECTOR_SEARCH):
        sq = SubQuestion(question=question, preferred_tool=tool, order=0, status="pending")
        return ground_in_schema([sq], SCHEMA)[0].preferred_tool

    assert routed("Who are NVIDIA's main competitors?") == ToolName.GRAPH_QUERY
    assert routed("Which foundries does NVIDIA use?") == ToolName.GRAPH_QUERY
    assert routed("Which foundries does AMD use?") == ToolName.VECTOR_SEARCH            # no supplier facts for AMD
    assert routed("Why does NVIDIA depend on a small number of customers?") == ToolName.VECTOR_SEARCH
    assert routed("How does NVIDIA describe competition from AMD?") == ToolName.VECTOR_SEARCH
    assert routed("Who are Qorvo's competitors?", ToolName.GRAPH_QUERY) == ToolName.VECTOR_SEARCH
    # a description is not a list, whichever tool the planner first chose
    how = "How does NVIDIA's Compute & Networking segment serve data center customers?"
    assert routed(how) == ToolName.VECTOR_SEARCH and routed(how, ToolName.GRAPH_QUERY) == ToolName.VECTOR_SEARCH
    assert keep_fact_lookup_whole(how, [], SCHEMA) == []
    assert routed("How much revenue did NVIDIA's segments report?") == ToolName.GRAPH_QUERY

    whole = keep_fact_lookup_whole("How much revenue did each of AMD's segments report?", [
        SubQuestion(question="What do AMD's filings disclose about segments?", preferred_tool=ToolName.VECTOR_SEARCH,
                    order=0, status="pending")], SCHEMA)
    assert [(s.question, s.preferred_tool) for s in whole] == [
        ("How much revenue did each of AMD's segments report?", ToolName.GRAPH_QUERY)]


def test_the_rows_of_one_filing_are_one_evidence_item():
    lines = ["Found 4 result(s):", "Note: as reported in each company's own annual report.",
             "  1. company: NVIDIA Corporation, competitor: Intel Corporation, source: Item 1 of Form 10-K, source_document_id: DOC-NVDA-10-K-2026",
             "  2. company: NVIDIA Corporation, competitor: Huawei, source: Item 1 of Form 10-K, source_document_id: DOC-NVDA-10-K-2026",
             "  3. company: Advanced Micro Devices, competitor: Intel Corporation, source: Item 1 of Form 10-K, source_document_id: DOC-AMD-10-K-2026",
             "  4. comparison: named as a competitor by all of NVIDIA Corporation, Advanced Micro Devices: Intel Corporation"]
    result = ToolResult(content="\n".join(lines), source_refs=[], raw_confidence=0.9, latency_ms=1.0,
                        tool_name=ToolName.GRAPH_QUERY, metadata={"cypher": "MATCH …", "fact_lookup": "relationship"})
    items = build_evidence_registry([result], ["sq1"])
    assert [(i.document_id, i.section) for i in items] == [
        ("DOC-NVDA-10-K-2026", "Business relationships"), ("DOC-AMD-10-K-2026", "Business relationships")]
    assert "Huawei" in items[0].text and "source_document_id" not in items[0].text
    assert "named as a competitor by all of NVIDIA Corporation, Advanced Micro Devices" in items[1].text


def test_the_schema_summary_lists_the_properties_that_say_what_a_fact_is():
    from app.tools.schema_tool import _main_properties

    props = ["xbrl_tag", "xbrl_member", "xbrl_fact_id", "xbrl_axis", "value", "unit", "fiscal_year", "period_end",
             "period_start", "source_document_id", "accession_number", "company", "ticker", "filing_date",
             "share_of_revenue_pct"]
    text = _main_properties(props)
    assert all(p in text for p in ("value", "unit", "fiscal_year", "period_end", "source_document_id"))
    assert "xbrl_fact_id" not in text and text.endswith("(+5 more, for provenance)")
    assert _main_properties(["valid_to", "valid_from", "title"]) == "title, valid_from, valid_to"

"""Figures and auditors answered from the sourced facts with fixed queries (app/tools/fact_lookup.py)
and the planning rules that send such questions there (app/agents/decomposition.py)."""

from app.agents.decomposition import ground_in_schema, keep_fact_lookup_whole
from app.models.retrieval import SubQuestion
from app.models.retrieval import ToolName
from app.tools.fact_lookup import (
    FactIntent, auditor_records, detect_fact_intent, fact_query, financial_records, money,
)

ALL = "AMAT, AMD, AVGO, INTC, KLAC, LRCX, MU, NVDA, QCOM, TXN"
SCHEMA = (
    "Relationship Types: HAS_CEO, BOARD_MEMBER, HAS_EXECUTIVE, REPORTED_METRIC, AUDITED_BY\n\n"
    "Relationship Coverage (companies with data):\n"
    f"  HAS_CEO: {ALL}\n  BOARD_MEMBER: {ALL}\n  HAS_EXECUTIVE: {ALL}\n  REPORTED_METRIC: {ALL}\n  AUDITED_BY: {ALL}\n"
)
NO_FACTS = SCHEMA.replace(f"  REPORTED_METRIC: {ALL}\n", "  REPORTED_METRIC: AMD\n")


# ── recognising what is asked ────────────────────────────────────────────────

def test_figure_question_names_concept_company_and_fiscal_year():
    intent = detect_fact_intent("What was Lam Research's revenue in fiscal 2026?")
    assert (intent.kind, intent.tickers, intent.concepts, intent.years) == ("financial", ["LRCX"], ["revenue"], [2026])
    assert intent.growth is False and intent.rel_type == "REPORTED_METRIC"


def test_growth_share_margin_and_year_span_wording():
    growth = detect_fact_intent("How did Micron's net income change from 2024 to 2025?")
    assert growth.concepts == ["net_income"] and growth.years == [2024, 2025] and growth.growth is True
    share = detect_fact_intent("What share of revenue did KLA spend on research and development?")
    assert share.concepts == ["rd_expense", "rd_pct_of_revenue"] and share.years == []
    margin = detect_fact_intent("What was Broadcom's gross margin over the last three fiscal years?")
    assert margin.concepts == ["gross_margin_pct", "gross_profit"] and margin.span == 3
    several = detect_fact_intent("Which is larger, AMD's or Intel's operating cash flow?")
    assert several.tickers == ["AMD", "INTC"] and several.concepts == ["operating_cash_flow"]


def test_partial_figures_and_other_topics_are_left_to_the_text():
    # a segment's revenue and a customer's share are not consolidated figures: since Phase 6 Step 4
    # they have their own lookup (relationship_lookup.py); a regional figure still has none
    assert detect_fact_intent("What was AMD's Data Center segment revenue in 2025?").kind == "relationship"
    assert detect_fact_intent("Which customers accounted for more than 10% of Qualcomm's revenue?").kind == "relationship"
    assert detect_fact_intent("What was AMD's revenue by region in 2025?") is None
    assert detect_fact_intent("What does Intel say about export controls?") is None
    assert detect_fact_intent("What was revenue in 2025?") is None                 # no company named


def test_auditor_questions_but_not_the_audit_committee():
    intent = detect_fact_intent("Did Lam Research change its auditor, and to which firm?")
    assert (intent.kind, intent.tickers, intent.rel_type) == ("auditor", ["LRCX"], "AUDITED_BY")
    assert detect_fact_intent("Who chairs NVIDIA's audit committee?") is None


def test_follow_up_takes_the_company_from_the_prior_finding():
    intent = detect_fact_intent("What was its revenue in 2025?", context="The company is Texas Instruments.")
    assert intent.tickers == ["TXN"]


# ── evidence rows: every number written in code ──────────────────────────────

def _row(**changes):
    row = {"ticker": "LRCX", "company": "Lam Research", "concept": "revenue", "label": "Revenue", "fiscal_year": 2026,
           "period_start": "2025-06-30", "period_end": "2026-06-28", "value": 23_232_700_000, "unit": "USD",
           "xbrl_tag": "us-gaap:Revenues", "accession_number": "0000707549-26-000037", "form": "10-K",
           "source_document_id": "DOC-LRCX-10-K-2026", "comparative_in_document_id": None, "derived": False,
           "formula": None, "prior_fiscal_year": 2025, "prior_value": 18_435_600_000,
           "prior_basis": "as reported in the fiscal 2026 10-K", "yoy_pct": 26.02, "yoy_change": 4_797_100_000,
           "amended": False, "restated_later_value": None}
    row.update(changes)
    return row


def test_money_gives_millions_and_billions():
    assert money(5_995_400_000) == "$5,995.4 million ($6.00 billion)"
    assert money(726_122_000) == "$726.1 million"
    assert money(-885_000_000) == "-$885.0 million"


def test_financial_record_carries_value_change_period_and_source():
    intent = FactIntent("financial", ["LRCX"], ["revenue"], [2026])
    earlier = _row(fiscal_year=2025, value=18_435_600_000, source_document_id="DOC-LRCX-10-K-2025")
    [record] = financial_records([_row(), earlier], intent)
    assert record == {
        "company": "Lam Research", "metric": "Revenue", "fiscal_year": 2026,
        "period": "2025-06-30 to 2026-06-28", "value": "$23,232.7 million ($23.23 billion)",
        "change_from_prior_year": "+26.0% (from $18,435.6 million ($18.44 billion) in fiscal 2025, "
                                  "as reported in the fiscal 2026 10-K)",
        "source": "SEC XBRL us-gaap:Revenues in Form 10-K accession 0000707549-26-000037",
        "source_document_id": "DOC-LRCX-10-K-2026",
    }


def test_latest_year_by_default_and_a_span_of_years():
    rows = [_row(), _row(fiscal_year=2025), _row(fiscal_year=2024)]
    assert [r["fiscal_year"] for r in financial_records(rows, FactIntent("financial", ["LRCX"], ["revenue"]))] == [2026]
    three = financial_records(rows, FactIntent("financial", ["LRCX"], ["revenue"], span=3))
    assert [r["fiscal_year"] for r in three] == [2026, 2025, 2024]
    # a year outside the facts: the latest year is shown, labelled with its own fiscal year
    assert [r["fiscal_year"] for r in financial_records(rows, FactIntent("financial", ["LRCX"], ["revenue"], [2031]))] == [2026]


def test_ratio_loss_restatement_and_derived_source():
    margin = _row(concept="gross_margin_pct", label="Gross margin", value=50.5, unit="percent", xbrl_tag=None,
                  derived=True, formula="gross_profit / revenue * 100", prior_value=48.7, yoy_change=1.8, yoy_pct=None)
    loss = _row(concept="net_income", label="Net income", value=-267_000_000, prior_value=-18_756_000_000,
                yoy_pct=None, yoy_change=18_489_000_000, restated_later_value=-300_000_000)
    intent = FactIntent("financial", ["LRCX"], ["gross_margin_pct", "net_income"])
    by_metric = {r["metric"]: r for r in financial_records([margin, loss], intent)}
    assert by_metric["Gross margin"]["value"] == "50.5%"
    assert by_metric["Gross margin"]["change_from_prior_year"] == "+1.8 percentage points (from 48.7% in fiscal 2025)"
    assert by_metric["Gross margin"]["source"].startswith("computed in code (gross_profit / revenue * 100)")
    assert by_metric["Net income"]["value"] == "-$267.0 million (a loss)"
    assert by_metric["Net income"]["change_from_prior_year"].startswith("$18,489.0 million ($18.49 billion) (from -$18,756.0")
    assert by_metric["Net income"]["later_restated_to"] == "-$300.0 million"


def test_several_companies_get_a_comparison_made_in_code():
    amd = _row(ticker="AMD", company="Advanced Micro Devices", fiscal_year=2025, value=34_639_000_000, yoy_pct=34.3)
    intent = FactIntent("financial", ["LRCX", "AMD"], ["revenue"], growth=True)
    records = financial_records([_row(), amd], intent)
    comparisons = [r["comparison"] for r in records if "comparison" in r]
    assert comparisons[0].startswith("Revenue, highest first — Advanced Micro Devices $34,639.0 million")
    assert comparisons[1] == ("Revenue, change from the prior year, highest first — "
                              "Advanced Micro Devices +34.3% in fiscal 2025; Lam Research +26.0% in fiscal 2026")


def test_auditor_records_state_the_change():
    rows = [
        {"ticker": "LRCX", "company": "Lam Research", "auditor": "Ernst & Young LLP", "fiscal_year": 2025,
         "period": "2025-06-29", "auditor_since": "1981", "accession_number": "0000707549-25-000075",
         "source_document_id": "DOC-LRCX-10-K-2025", "section": "Report of Independent Registered Public Accounting Firm"},
        {"ticker": "LRCX", "company": "Lam Research", "auditor": "KPMG LLP", "fiscal_year": 2026,
         "period": "2026-06-28", "auditor_since": "2025", "accession_number": "0000707549-26-000037",
         "source_document_id": "DOC-LRCX-10-K-2026", "section": "Report of Independent Registered Public Accounting Firm"},
    ]
    records = auditor_records(rows, FactIntent("auditor", ["LRCX"]))
    assert records[1]["auditor"] == "KPMG LLP" and records[1]["auditor_since"] == "2025"
    assert records[-1]["auditor_change"] == "changed auditor: Ernst & Young LLP (fiscal 2025) then KPMG LLP (fiscal 2026)"
    same = auditor_records([rows[1], {**rows[1], "fiscal_year": 2027}], FactIntent("auditor", ["LRCX"]))
    assert same[-1]["auditor_change"] == "no change of auditor across fiscal 2026–2027"


def test_queries_are_fixed_and_parameterised():
    cypher, params = fact_query(FactIntent("financial", ["LRCX"], ["revenue"]))
    assert "$tickers" in cypher and "REPORTED_METRIC" in cypher and params == {"tickers": ["LRCX"], "concepts": ["revenue"]}
    cypher, params = fact_query(FactIntent("auditor", ["LRCX"]))
    assert "AUDITED_BY" in cypher and params == {"tickers": ["LRCX"]}


# ── planning ──────────────────────────────────────────────────────────────────

def _vector(question):
    return [SubQuestion(question=question, preferred_tool=ToolName.VECTOR_SEARCH, order=0, status="pending")]


def test_figure_sub_question_sent_to_text_is_routed_to_the_facts():
    [sq] = ground_in_schema(_vector("What do Micron's SEC filings report as its revenue for fiscal 2025?"), SCHEMA)
    assert sq.preferred_tool == ToolName.GRAPH_QUERY
    [why] = ground_in_schema(_vector("What drove the increase in Micron's revenue in fiscal 2025?"), SCHEMA)
    assert why.preferred_tool == ToolName.VECTOR_SEARCH                    # the explanation is in the text
    [segment] = ground_in_schema(_vector("What was Micron's revenue by segment in fiscal 2025?"), SCHEMA)
    assert segment.preferred_tool == ToolName.VECTOR_SEARCH
    [uncovered] = ground_in_schema(_vector("What was Micron's revenue in fiscal 2025?"), NO_FACTS)
    assert uncovered.preferred_tool == ToolName.VECTOR_SEARCH              # no facts for this company


def test_figure_lookup_is_kept_whole_as_asked():
    question = "How much did KLA spend on research and development in fiscal 2026, and what share of revenue was that?"
    split = _vector("What do KLA's filings disclose about R&D?") + _vector("What is KLA's revenue?")
    [whole] = keep_fact_lookup_whole(question, split, SCHEMA)
    assert whole.question == question and whole.preferred_tool == ToolName.GRAPH_QUERY
    comparison = "Which had the higher operating income in its latest fiscal year, AMD or Intel?"
    assert keep_fact_lookup_whole(comparison, split, SCHEMA)[0].question == comparison
    auditor = "Did Lam Research change its auditor, and to which firm?"
    assert keep_fact_lookup_whole(auditor, split, SCHEMA)[0].preferred_tool == ToolName.GRAPH_QUERY


def test_questions_that_ask_for_more_than_figures_are_left_to_the_decomposer():
    split = _vector("a") + _vector("b")
    for question in [
        "What was Intel's revenue in 2025, and what are its main products?",       # second part is not a figure
        "Why did Micron's revenue rise in fiscal 2025?",                           # asks why
        "What was NVIDIA's fiscal 2026 revenue, and which indices does its stock performance graph compare?",
        "What was Intel's net revenue in 2025, and who is its CFO?",
        "What does Texas Instruments say about its revenue outlook?",
    ]:
        assert keep_fact_lookup_whole(question, split, SCHEMA) == split, question
    assert keep_fact_lookup_whole("What was Micron's revenue in fiscal 2025?", split, NO_FACTS) == split


# ── evidence: one item per fact, each with its own filing ────────────────────

def test_each_fact_row_becomes_its_own_evidence_item():
    from app.agents.synthesis import build_evidence_registry
    from app.models.retrieval import SourceReference, ToolResult
    from app.tools.graph_query_tool import FACT_NOTES, _fact_source_refs, _records_to_text

    amd = _row(ticker="AMD", company="Advanced Micro Devices", fiscal_year=2025, value=34_639_000_000, yoy_pct=34.3,
               source_document_id="DOC-AMD-10-K-2026")
    records = financial_records([_row(), amd], FactIntent("financial", ["LRCX", "AMD"], ["revenue"]))
    refs = _fact_source_refs(records, "REPORTED_METRIC")
    assert [r.document_id for r in refs] == ["DOC-LRCX-10-K-2026", "DOC-AMD-10-K-2026"]
    head, _, rows = _records_to_text(records).partition("\n")
    result = ToolResult(content=f"{head}\n{FACT_NOTES['financial']}\n{rows}", source_refs=refs, raw_confidence=0.9,
                        tool_name=ToolName.GRAPH_QUERY, metadata={"fact_lookup": "financial", "cypher": "MATCH …"})
    items = build_evidence_registry([result])
    assert [i.document_id for i in items] == ["DOC-LRCX-10-K-2026", "DOC-AMD-10-K-2026", "Knowledge Graph"]
    assert items[0].text.startswith("company: Lam Research, metric: Revenue, fiscal_year: 2026")
    assert "$34,639.0 million" in items[1].text and items[2].text.startswith("comparison: Revenue, highest first")
    assert all(i.tool == "graph" and i.section == "SEC XBRL facts" for i in items)
    assert isinstance(items[0].source_ref, SourceReference) and items[2].source_ref is None

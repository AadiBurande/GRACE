"""
Unit tests for the claim validator (app/provenance/validator.py).

The cases come from real answers the pipeline produced: claims whose
citations resolved (so they were shown as "verified") but whose cited text
does not actually state them.
"""

from types import SimpleNamespace

from app.models.provenance import Claim
from app.provenance.validator import check_claim, exempt_terms, validate_claims

# Excerpts of real evidence items (NVIDIA filings, SEC EDGAR)
E37_ITEM11 = (
    "Item 11. Executive Compensation Information regarding our executive compensation required by this "
    "item will be contained in our 2025 Proxy Statement under the captions “Executive Compensation,” "
    "“Compensation Committee Interlocks and Insider Participation,” “Director Compensation,” and "
    "“Compensation Committee Report,” and is hereby incorporated by reference."
)
E105_EXPORT = (
    "For example, the USG is considering restrictions on the import and sale of certain automotive products "
    "in the United States, which if adopted and interpreted broadly, could impact our ability to develop and "
    "supply solutions for our automotive customers. While we work to enhance the resiliency and redundancy of "
    "our supply chain, which is currently concentrated in the Asia-Pacific region, new and existing export "
    "controls or changes to existing export controls could limit alternative manufacturing locations and "
    "negatively impact our business."
)
E36_INCOME = (
    "NVIDIA Corporation and Subsidiaries Consolidated Statements of Income (In millions, except per share data) "
    "Year Ended Jan 25, 2026 Jan 26, 2025 Jan 28, 2024 Revenue $ 215,938 $ 130,497 $ 60,922 "
    "Cost of revenue 62,475 32,639 16,621 Gross profit 153,463 97,858 44,301"
)
E2_HUANG = (
    "Prior to founding NVIDIA, Mr. Huang worked at LSI Logic, a semiconductor and software company, and "
    "Advanced Micro Devices, a global semiconductor company. He holds a BSEE degree from Oregon State "
    "University and an MSEE degree from Stanford University."
)
E35_TURNOVER = (
    "In fiscal year 2026, our turnover rate was 3.7 percent. We invest in employee development through "
    "on-the-job trainings and tuition reimbursement programs."
)


def _item(text, doc="DOC-NVDA-10-K-2026", tool="vector"):
    return SimpleNamespace(text=text, document_id=doc, section="Item 1A Risk Factors", tool=tool)


def _claim(text, ids):
    return Claim(claim=text, source_ids=[f"{i}: …" for i in ids], evidence_ids=ids, verified=True)


class TestNumbers:
    def test_figure_absent_from_cited_text_is_unsupported(self):
        reasons = check_claim(
            "NVIDIA's stock-based compensation expense for the year ended January 26, 2025, was $4,737 million.",
            [E37_ITEM11],
            {"nvidia"},
        )
        assert any("$4,737 million" in r for r in reasons)
        # The day of the month is not treated as a figure
        assert not any("“26”" in r for r in reasons)

    def test_figure_from_income_statement_is_supported(self):
        assert check_claim(
            "NVIDIA's revenue for the fiscal year 2026 was $215,938 million.", [E36_INCOME], {"nvidia"}
        ) == []

    def test_rounded_scaled_figure_is_supported(self):
        # 215,938 million ≈ $215.9 billion
        assert check_claim("NVIDIA reported revenue of $215.9 billion.", [E36_INCOME], {"nvidia"}) == []

    def test_percent_is_supported(self):
        assert check_claim(
            "NVIDIA's turnover rate in fiscal year 2026 was 3.7 percent.", [E35_TURNOVER], {"nvidia"}
        ) == []

    def test_filing_identifiers_are_not_figures(self):
        assert check_claim(
            "NVIDIA's 10-K lists export controls as a risk to its business.", [E105_EXPORT], {"nvidia"}
        ) == []


class TestInventedClauses:
    def test_added_clause_is_unsupported(self):
        reasons = check_claim(
            "NVIDIA's business could be negatively impacted by export controls that restrict the sale of "
            "certain products, leading to excess inventory and purchase obligations.",
            [E105_EXPORT],
            {"nvidia"},
        )
        assert reasons and "excess" in reasons[0]

    def test_faithful_paraphrase_is_supported(self):
        assert check_claim(
            "Jen-Hsun Huang holds a BSEE degree from Oregon State University and an MSEE degree from "
            "Stanford University.",
            [E2_HUANG],
            {"nvidia"},
        ) == []

    def test_empty_evidence_is_unsupported(self):
        assert check_claim("NVIDIA relies on TSMC.", [""], set())


class TestValidateClaims:
    def test_marks_unsupported_claims_and_keeps_supported_ones(self):
        items = {"E36": _item(E36_INCOME), "E37": _item(E37_ITEM11, "DOC-NVDA-10-K-2025")}
        claims = [
            _claim("NVIDIA's revenue for fiscal year 2026 was $215,938 million.", ["E36"]),
            _claim("NVIDIA's stock-based compensation expense was $4,737 million.", ["E37"]),
        ]
        out = validate_claims(claims, items, "What did NVIDIA report?")
        assert out[0].verified and out[0].validation_notes == []
        assert not out[1].verified and out[1].validation_notes
        # The claim keeps its citations so the UI can show the source it cited
        assert out[1].evidence_ids == ["E37"]

    def test_filing_company_is_exempt_even_when_text_says_we(self):
        items = {"E1": _item("Our supply chain is concentrated in the Asia-Pacific region.")}
        out = validate_claims(
            [_claim("NVIDIA's supply chain is concentrated in the Asia-Pacific region.", ["E1"])],
            items,
            "Where is the supply chain concentrated?",
        )
        assert out[0].verified

    def test_graph_rows_only_get_the_number_check(self):
        items = {"E4": _item("person: Lip-Bu Tan, title: Chief Executive Officer", "Knowledge Graph", tool="graph")}
        out = validate_claims([_claim("Intel's current CEO is Lip-Bu Tan.", ["E4"])], items, "Who is Intel's CEO?")
        assert out[0].verified

    def test_exempt_terms_include_question_names_and_tickers(self):
        terms = exempt_terms("Compare NVIDIA and AMD", [_item("x", "DOC-INTC-10-K-2026")])
        assert {"nvidia", "amd", "intc", "intel"} <= terms


class TestSubQuestionFraming:
    def test_framing_words_from_the_sub_question_are_exempt(self):
        # Real case: a faithful Intel claim was flagged only for its framing words
        text = (
            "Disruptions at our fabrication and assembly and test facilities due to accidents, maintenance "
            "issues, power interruptions or natural disasters could disrupt our production."
        )
        claim = _claim(
            "Intel faces supply chain risks including disruptions at fabrication and assembly and test "
            "facilities due to accidents, maintenance issues, power interruptions or natural disasters.",
            ["E1"],
        )
        items = {"E1": _item(text, "DOC-INTC-10-K-2026")}
        flagged = validate_claims([claim], items, "Compare supply chain risk")
        framed = validate_claims(
            [claim], items, "Compare supply chain risk", sub_question="What supply chain risks does Intel disclose?"
        )
        assert not flagged[0].verified
        assert framed[0].verified

    def test_invented_facts_still_fail_with_framing_exempt(self):
        items = {"E1": _item(E105_EXPORT, "DOC-NVDA-10-K-2025")}
        out = validate_claims(
            [_claim("NVIDIA's export controls risk leads to excess inventory and purchase obligations.", ["E1"])],
            items,
            "Compare export controls",
            sub_question="What export controls risks does NVIDIA disclose?",
        )
        assert not out[0].verified

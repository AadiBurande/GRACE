"""Business relationships from an annual report (app/graph/relationships.py)."""

import json

from app.graph.entity_resolution import CompanyRef
from app.graph.relationships import (
    COMPETITOR, CUSTOMER, PRODUCT, SEGMENT, SUPPLIER, Organisations, defined_short_names, extract_text_records,
    ground, mark_aggregates, merge_filing_records, org_display, org_key, select_passages, structured_records,
)

COMPANIES = {
    "NVDA": CompanyRef("NVDA", "NVIDIA Corporation", ["NVIDIA", "NVIDIA Corporation", "NVDA"]),
    "AMD": CompanyRef("AMD", "Advanced Micro Devices", ["AMD", "Advanced Micro Devices"]),
    "INTC": CompanyRef("INTC", "Intel Corporation", ["Intel", "Intel Corporation", "INTC"]),
    "MU": CompanyRef("MU", "Micron Technology", ["MU", "Micron", "Micron Technology"]),
    "LRCX": CompanyRef("LRCX", "Lam Research", ["Lam", "Lam Research", "LRCX"], ["Lam"]),
}
ORGS = Organisations(COMPANIES, {"Taiwan Semiconductor Manufacturing Company": ["TSMC", "Taiwan Semiconductor"]})

BUSINESS = (
    "We utilize foundries, such as Taiwan Semiconductor Manufacturing Company Limited, or TSMC, and Samsung "
    "Electronics Co., Ltd., or Samsung, to produce our semiconductor wafers. We purchase memory from SK Hynix Inc., "
    "Micron Technology, Inc., and Samsung. Competition The market for our products is intensely competitive. "
    "Our current competitors include suppliers of GPUs such as Advanced Micro Devices, Inc., or AMD, Huawei "
    "Technologies Co. Ltd., or Huawei, and Intel Corporation, or Intel. Our customers include cloud service providers. "
    "Sales to one customer, Customer A, represented 12% of total revenue for fiscal year 2026."
)


def test_names_lose_their_legal_form_and_short_form():
    assert org_display("Samsung Electronics Co., Ltd.") == "Samsung Electronics"
    assert org_display("Advanced Micro Devices, Inc., or AMD") == "Advanced Micro Devices"
    assert org_display("Scientific Components Corporation (d/b/a Mini-Circuits") == "Scientific Components"
    assert org_key("Micron Technology, Inc.") == org_key("Micron") == "micron"
    assert org_key("SK Hynix Inc.") == "sk hynix"


def test_a_counterparty_in_the_corpus_is_linked_and_any_other_kept_as_external():
    assert ORGS.resolve("Advanced Micro Devices, Inc.") == {"name": "Advanced Micro Devices", "ticker": "AMD", "id": "COMPANY-AMD"}
    assert ORGS.resolve("Intel")["ticker"] == "INTC" and ORGS.resolve("Micron Technology, Inc.")["ticker"] == "MU"
    assert ORGS.resolve("Lam")["ticker"] == "LRCX" and ORGS.resolve("lam")["ticker"] is None      # a word as written only
    tsmc = ORGS.resolve("TSMC")
    assert tsmc == ORGS.resolve("Taiwan Semiconductor Manufacturing Company Limited")
    assert tsmc == {"name": "Taiwan Semiconductor Manufacturing Company", "ticker": None, "id": "ORG-TAIWAN-SEMICONDUCTOR-MANUFACTURING"}
    assert ORGS.resolve("Huawei Technologies Co. Ltd.")["id"] == "ORG-HUAWEI"


def test_short_names_the_filing_defines():
    short = defined_short_names(BUSINESS + ' We sell to Apple Inc. ("Apple") through contract manufacturers.')
    assert short["TSMC"] == "Taiwan Semiconductor Manufacturing Company" and short["Samsung"] == "Samsung Electronics"
    assert short["Apple"] == "Apple"


def test_a_total_tagged_beside_its_parts_is_marked():
    rows = [{"name": n, "value": v} for n, v in (("Data Center", 193.7), ("Compute", 162.3), ("Networking", 31.4), ("Gaming", 16.0))]
    mark_aggregates(rows)
    assert rows[0]["includes"] == ["Compute", "Networking"] and "includes" not in rows[3]


def test_structured_records_from_inline_xbrl():
    from tests.unit.test_ixbrl import HTML

    records = structured_records(HTML, "Compute & Networking and Graphics. Data Center.", {"2026-01-25": 2026},
                                 {"2026-01-25": 215_938_000_000.0})
    segments = {r["name"]: r for r in records if r["kind"] == SEGMENT}
    assert set(segments) == {"Compute & Networking", "Graphics"}
    cn = segments["Compute & Networking"]
    assert cn["value"] == 193_479_000_000.0 and cn["fiscal_year"] == 2026 and cn["share_of_revenue_pct"] == 89.6
    assert cn["segments_sum_to_revenue"] is True and cn["xbrl_member"] == "nvda:ComputeAndNetworkingSegmentMember"
    assert cn["period_start"] == "2025-01-27" and cn["source"] == "inline XBRL"
    customers = [r for r in records if r["kind"] == CUSTOMER]
    assert {(r["name"], r["percent"], r["of"], r["named"]) for r in customers} == {
        ("Customer A (not named in the filing)", 12.0, "revenue", False),
        ("Customer A (not named in the filing)", 25.0, "accounts receivable", False)}


def test_passages_are_chosen_by_what_they_talk_about():
    chunks = [
        {"chunk_id": "biz", "is_parent": True, "section_group": "Item 1", "text": BUSINESS},
        {"chunk_id": "risk", "is_parent": True, "section_group": "Item 1A", "text": "Competition could harm us. " * 3},
        {"chunk_id": "md&a", "is_parent": True, "section_group": "Item 7", "text": BUSINESS},
        {"chunk_id": "child", "is_parent": False, "section_group": "Item 1", "text": BUSINESS},
    ]
    assert [c["chunk_id"] for c in select_passages(chunks, COMPETITOR)] == ["biz"]
    assert [c["chunk_id"] for c in select_passages(chunks, SUPPLIER)] == ["biz"]


def test_only_what_the_passage_supports_is_kept():
    own = ["NVIDIA Corporation", "NVIDIA", "NVDA"]
    asked = [{"name": "Advanced Micro Devices, Inc., or AMD", "detail": "GPUs"}, {"name": "Intel Corporation"},
             {"name": "Qualcomm"},                          # not in the passage
             {"name": "NVIDIA"},                            # the filer itself
             {"name": "cloud service providers"},           # a kind of company
             {"name": "SK Hynix Inc."}]                     # named, but as a supplier: no competition wording near it
    found = ground(COMPETITOR, asked, BUSINESS, own)
    assert [f["name"] for f in found] == ["Advanced Micro Devices, Inc., or AMD", "Intel Corporation"], found
    assert found[0]["detail"] == "GPUs" and "Our current competitors include" in found[0]["quote"]
    suppliers = ground(SUPPLIER, [{"name": "SK Hynix Inc.", "detail": "memory"}, {"name": "Samsung"}], BUSINESS, own)
    assert [s["name"] for s in suppliers] == ["SK Hynix Inc", "Samsung"]


def test_a_customer_is_a_name_or_label_and_its_percentage_must_be_printed():
    own = ["NVIDIA"]
    asked = [{"name": "Customer A", "percent": 12, "of": "revenue", "fiscal_year": 2026},
             {"name": "cloud service providers"}, {"name": "CSPs"},
             {"name": "Samsung", "percent": 40, "of": "revenue"}]            # 40% is nowhere in the passage
    found = ground(CUSTOMER, asked, BUSINESS + " CSPs buy our products.", own)
    # Samsung is in the passage, but as a foundry: no sentence about customers names it
    assert [(f["name"], f.get("percent"), f.get("of")) for f in found] == [("Customer A", 12.0, "revenue")]
    qorvo = 'Samsung Electronics Co., Ltd. ("Samsung") accounted for 10% of total revenue in fiscal 2026.'
    wrong = ground(CUSTOMER, [{"name": "Samsung", "percent": 40, "of": "revenue"}], qorvo, ["Qorvo"])
    assert [(f["name"], f.get("percent")) for f in wrong] == [("Samsung", None)]          # the customer, not the invented share
    right = ground(CUSTOMER, [{"name": "Samsung", "percent": 10, "of": "revenue"}], qorvo, ["Qorvo"])
    assert (right[0]["percent"], right[0]["of"]) == (10.0, "revenue")
    assert found[0]["stated_year"] == 2026 and "represented 12% of total revenue" in found[0]["quote"]


def test_text_and_tagged_records_of_one_filing_are_merged():
    structured = [
        {"kind": CUSTOMER, "name": "Apple", "named": True, "group": False, "percent": 50.0, "of": "revenue",
         "fiscal_year": 2026, "period_start": "2025-03-30", "period_end": "2026-03-28", "source": "inline XBRL",
         "xbrl_tag": "us-gaap:ConcentrationRiskPercentage1", "xbrl_member": "qrvo:AppleMember"},
        {"kind": CUSTOMER, "name": "Customer B (not named in the filing)", "named": False, "group": False, "percent": 11.0,
         "of": "revenue", "fiscal_year": 2026, "period_start": "2025-03-30", "period_end": "2026-03-28",
         "source": "inline XBRL", "xbrl_tag": "t", "xbrl_member": "qrvo:CustomerBMember"},
    ]
    text = [
        {"kind": CUSTOMER, "name": "Apple Inc.", "percent": 50.0, "of": "revenue", "quote": "Apple … 50%", "source": "filing text",
         "section": "Item 1 Business", "source_chunk_id": "c1"},
        {"kind": COMPETITOR, "name": "Intel Corporation, or Intel", "source": "filing text", "quote": "q", "section": "s", "source_chunk_id": "c2"},
        {"kind": COMPETITOR, "name": "Intel", "detail": "CPUs", "source": "filing text", "quote": "q2", "section": "s", "source_chunk_id": "c3"},
        {"kind": SUPPLIER, "name": "TSMC", "detail": "wafer foundry", "source": "filing text", "quote": "q", "section": "s", "source_chunk_id": "c2"},
    ]
    merged = merge_filing_records(structured, text, ORGS, {"TSMC": "Taiwan Semiconductor Manufacturing Company"},
                                  2026, "2025-03-30", "2026-03-28")
    customers = [r for r in merged if r["kind"] == CUSTOMER]
    apple = next(r for r in customers if r["name"] == "Apple")
    assert len(customers) == 2 and apple["confirmed_by_xbrl"] is True and apple["xbrl_member"] == "qrvo:AppleMember"
    assert apple["fiscal_year"] == 2026 and apple["period_end"] == "2026-03-28" and apple["source"] == "filing text"
    intel = [r for r in merged if r["kind"] == COMPETITOR]
    assert len(intel) == 1 and intel[0]["target_ticker"] == "INTC" and intel[0]["detail"] == "CPUs"
    tsmc = next(r for r in merged if r["kind"] == SUPPLIER)
    assert tsmc["name"] == "Taiwan Semiconductor Manufacturing Company" and tsmc["target_ticker"] is None


class _Scripted:
    def __init__(self):
        self.asked = []

    async def generate_structured(self, prompt, output_model, **kwargs):
        kind = ("competitor" if "as a competitor" in prompt else "supplier" if "as a supplier" in prompt
                else "customer" if "customer of" in prompt else "product")
        self.asked.append(kind)
        answers = {
            "competitor": {"items": [{"name": "Advanced Micro Devices, Inc.", "detail": "GPUs"}, {"name": "Arm"}]},
            "supplier": {"items": [{"name": "Taiwan Semiconductor Manufacturing Company Limited", "detail": "wafers"}]},
            "customer": {"items": [{"name": "Customer A", "percent": 12, "of": "revenue", "fiscal_year": 2026}]},
            "product": {"items": ["GeForce GPUs", "semiconductor wafers", "Quadro"]},
        }
        return output_model(**answers[kind])


async def test_extraction_asks_one_narrow_question_per_passage_and_caches_the_answers(tmp_path):
    text = BUSINESS + " Our products include GeForce GPUs for gaming. GeForce GPUs are sold worldwide. Our products evolve."
    (tmp_path / "chunks.json").write_text(json.dumps([
        {"chunk_id": "c1", "is_parent": True, "section_group": "Item 1", "section": "Item 1 Business", "text": text}]), encoding="utf-8")
    llm = _Scripted()
    records = await extract_text_records(tmp_path, COMPANIES["NVDA"], llm=llm)
    assert sorted(llm.asked) == ["competitor", "customer", "product", "supplier"]
    by_kind = {k: [r["name"] for r in records if r["kind"] == k] for k in (COMPETITOR, SUPPLIER, CUSTOMER, PRODUCT)}
    assert by_kind[COMPETITOR] == ["Advanced Micro Devices, Inc"]                 # "Arm" is not in the passage
    assert by_kind[SUPPLIER] == ["Taiwan Semiconductor Manufacturing Company Limited"] and by_kind[CUSTOMER] == ["Customer A"]
    assert by_kind[PRODUCT] == ["GeForce GPUs"]                 # named twice in Item 1; the others once or never
    assert all(r["source"] == "filing text" and r["section"] == "Item 1 Business" and r["source_chunk_id"] == "c1" for r in records)

    again = _Scripted()
    assert await extract_text_records(tmp_path, COMPANIES["NVDA"], llm=again) == records and again.asked == []

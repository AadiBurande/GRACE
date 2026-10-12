"""Dimensional facts read from a filing's inline XBRL (app/financials/ixbrl.py)."""

from app.financials import ixbrl


def _context(cid, start, end, members=()):
    dims = "".join(f'<xbrldi:explicitMember dimension="{axis}">{member}</xbrldi:explicitMember>' for axis, member in members)
    period = (f"<xbrli:startDate>{start}</xbrli:startDate><xbrli:endDate>{end}</xbrli:endDate>" if start
              else f"<xbrli:instant>{end}</xbrli:instant>")
    return (f'<xbrli:context id="{cid}"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier>'
            f"<xbrli:segment>{dims}</xbrli:segment></xbrli:entity><xbrli:period>{period}</xbrli:period></xbrli:context>")


def _fact(name, cid, text, scale="6", extra=""):
    return f'<ix:nonFraction unitRef="usd" contextRef="{cid}" decimals="-6" name="{name}" scale="{scale}" {extra}id="f-{cid}">{text}</ix:nonFraction>'


SEG, PROD, CUST = "us-gaap:StatementBusinessSegmentsAxis", "srt:ProductOrServiceAxis", "srt:MajorCustomersAxis"
YEAR = ("2025-01-27", "2026-01-25")
HTML = "".join([
    _context("c1", *YEAR, [(SEG, "nvda:ComputeAndNetworkingSegmentMember")]),
    _context("c2", *YEAR, [(SEG, "nvda:GraphicsSegmentMember"), ("us-gaap:ConsolidationItemsAxis", "us-gaap:OperatingSegmentsMember")]),
    _context("c3", *YEAR, [(SEG, "nvda:GraphicsSegmentMember"), ("srt:StatementGeographicalAxis", "country:US")]),
    _context("c4", "2025-10-27", "2026-01-25", [(SEG, "nvda:GraphicsSegmentMember")]),          # a quarter
    _context("c5", *YEAR, [(PROD, "nvda:DataCenterMember")]),
    _context("c6", *YEAR, [(CUST, "nvda:CustomerAMember"), ("us-gaap:ConcentrationRiskByTypeAxis", "us-gaap:CustomerConcentrationRiskMember"),
                           ("us-gaap:ConcentrationRiskByBenchmarkAxis", "us-gaap:SalesRevenueNetMember")]),
    _context("c7", None, "2026-01-25", [(CUST, "nvda:CustomerAMember"),
                                        ("us-gaap:ConcentrationRiskByBenchmarkAxis", "us-gaap:AccountsReceivableMember")]),
    _context("c8", *YEAR),
    "<p>Compute &amp; Networking revenue was ", _fact("us-gaap:Revenues", "c1", "193,479"), "</p>",
    _fact("us-gaap:Revenues", "c2", "22,459"), _fact("us-gaap:Revenues", "c3", "9,000"), _fact("us-gaap:Revenues", "c4", "6,000"),
    _fact("us-gaap:Revenues", "c5", "193.7", scale="9"), _fact("us-gaap:Revenues", "c8", "215,938"),
    '<ix:nonFraction unitRef="number" contextRef="c6" decimals="2" name="us-gaap:ConcentrationRiskPercentage1" scale="-2" id="p1">12</ix:nonFraction>',
    '<ix:nonFraction unitRef="number" contextRef="c7" decimals="2" name="us-gaap:ConcentrationRiskPercentage1" scale="-2" id="p2">25</ix:nonFraction>',
    _fact("us-gaap:OperatingIncomeLoss", "c1", "(1,234)", extra='sign="-" '),
])


def test_contexts_carry_period_and_dimensions():
    contexts = ixbrl.parse_contexts(HTML)
    assert contexts["c1"].dims == {"StatementBusinessSegmentsAxis": "ComputeAndNetworkingSegmentMember"}
    assert contexts["c1"].days == 363 and contexts["c7"].start is None and contexts["c7"].days is None


def test_numbers_use_scale_and_sign():
    facts = {f.fact_id: f for f in ixbrl.parse_facts(HTML)}
    assert facts["f-c1"].value in (193_479_000_000.0, -1_234_000_000.0)           # two facts share the context id
    values = sorted(f.value for f in ixbrl.parse_facts(HTML, {"OperatingIncomeLoss"}))
    assert values == [-1_234_000_000.0]
    assert [f.value for f in ixbrl.parse_facts(HTML, {"Revenues"}) if f.context.dims == {}] == [215_938_000_000.0]


def test_segment_revenue_is_the_annual_figure_on_the_segment_axis_alone():
    rows = ixbrl.breakdown(ixbrl.parse_facts(HTML), ixbrl.SEGMENT_AXIS)
    assert {(r["member"], r["value"]) for r in rows} == {
        ("ComputeAndNetworkingSegmentMember", 193_479_000_000.0), ("GraphicsSegmentMember", 22_459_000_000.0)}
    # not the segment's US revenue (a second axis), nor its quarter
    assert all(r["period_start"] == YEAR[0] and r["tag"] == "us-gaap:Revenues" for r in rows)
    products = ixbrl.breakdown(ixbrl.parse_facts(HTML), ixbrl.PRODUCT_AXIS)
    assert [(r["member"], r["value"]) for r in products] == [("DataCenterMember", 193_700_000_000.0)]


def test_customer_shares_say_what_they_are_a_share_of():
    shares = ixbrl.customer_shares(ixbrl.parse_facts(HTML))
    assert {(s["member"], s["benchmark"], s["percent"]) for s in shares} == {
        ("CustomerAMember", "revenue", 12.0), ("CustomerAMember", "accounts receivable", 25.0)}


def test_member_names_are_written_as_the_filing_writes_them():
    text = ("Our Compute & Networking segment grew. Compute & Networking includes Data Center. "
            "Subscriptions and services revenue. Advanced Cellular Group (“ACG”) and Materials Solutions (MS) division.")
    assert ixbrl.member_label("ComputeAndNetworkingSegmentMember", text) == "Compute & Networking"
    assert ixbrl.member_label("SubscriptionsandServicesMember", text) == "Subscriptions and services"
    assert ixbrl.member_label("MaterialsSolutionsMSMember", text) == "Materials Solutions (MS)"
    assert ixbrl.member_label("SemiconductorTestMember", text) == "Semiconductor Test"       # not in the text: spelt out
    assert ixbrl.member_words("CustomerOneMember") == ["Customer", "One"]


def test_a_standard_tag_takes_the_label_the_filing_prints_beside_the_figure():
    text = ("CONSOLIDATED STATEMENTS OF INCOME Year Ended October 31, 2025 2024 Revenue: Time-based products $ 3,489,609 "
            "$ 3,224,299 Upfront products 2,010,602 1,802,222 Total products revenue 5,500,211 5,026,521")
    assert ixbrl.label_beside_figure(3_489_609_000.0, text) == "Time-based products"
    assert ixbrl.label_beside_figure(2_010_602_000.0, text) == "Upfront products"
    assert ixbrl.label_beside_figure(5_500_211_000.0, text) == ""            # a total is not a line of its own
    assert ixbrl.label_beside_figure(1.0, text) == ""

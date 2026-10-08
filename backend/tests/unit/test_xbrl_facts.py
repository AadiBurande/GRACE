"""Annual facts and derived metrics from SEC company-facts JSON (app/financials/xbrl.py)."""

from app.financials.xbrl import annual_reports, fiscal_years, select_facts

# A filer whose fiscal year ends in late January and is named for the calendar year it ends in
FY24 = ("2023-01-30", "2024-01-28")
FY25 = ("2024-01-29", "2025-01-26")
FY26 = ("2025-01-27", "2026-01-25")
K24, K25, K26 = "0001-24-000001", "0001-25-000001", "0001-26-000001"


def _f(period, value, accn, fy, form="10-K", filed=None):
    return {"start": period[0], "end": period[1], "val": value, "accn": accn, "fy": fy, "fp": "FY", "form": form,
            "filed": filed or f"{fy}-02-25"}


def _instant(end, value, accn, fy):
    return {"end": end, "val": value, "accn": accn, "fy": fy, "fp": "FY", "form": "10-K", "filed": f"{fy}-02-25"}


def _facts(**tags):
    return {"facts": {"us-gaap": {tag: {"units": {"USD": rows}} for tag, rows in tags.items()}}}


def _company(**extra):
    tags = dict(
        Revenues=[_f(FY24, 60_000, K24, 2024), _f(FY24, 60_000, K25, 2025), _f(FY25, 130_000, K25, 2025),
                  _f(FY25, 130_000, K26, 2026), _f(FY26, 215_000, K26, 2026),
                  # a quarter inside the 10-K's facts is not an annual value
                  {"start": "2025-10-27", "end": "2026-01-25", "val": 68_000, "accn": K26, "fy": 2026, "fp": "Q4",
                   "form": "10-K", "filed": "2026-02-25"}],
        GrossProfit=[_f(FY25, 97_500, K25, 2025), _f(FY25, 97_500, K26, 2026), _f(FY26, 153_000, K26, 2026)],
        ResearchAndDevelopmentExpense=[_f(FY25, 13_000, K25, 2025), _f(FY26, 18_500, K26, 2026)],
        Assets=[_instant(FY25[1], 111_000, K25, 2025), _instant(FY25[1], 111_000, K26, 2026),
                _instant(FY26[1], 206_000, K26, 2026)],
    )
    tags.update(extra)
    return _facts(**tags)


def _by(result):
    return {(f["concept"], f["fiscal_year"]): f for f in result["facts"]}


def test_fiscal_year_is_the_filing_companys_own():
    reports = annual_reports(_company())
    assert [(r["accession_number"], r["fiscal_year"], r["period_end"]) for r in reports] == [
        (K24, 2024, FY24[1]), (K25, 2025, FY25[1]), (K26, 2026, FY26[1])]
    years = fiscal_years(_company())
    assert [y["fiscal_year"] for y in years] == [2024, 2025, 2026]
    assert years[1]["original"]["accession_number"] == K25 and [r["accession_number"] for r in years[1]["later"]] == [K26]


def test_value_comes_from_the_original_10k_with_its_source():
    facts = _by(select_facts(_company()))
    revenue = facts[("revenue", 2026)]
    assert revenue["value"] == 215_000 and revenue["unit"] == "USD" and revenue["xbrl_tag"] == "us-gaap:Revenues"
    assert revenue["accession_number"] == K26 and revenue["form"] == "10-K"
    assert (revenue["period_start"], revenue["period_end"]) == FY26
    # the same period seen again as a comparative in the next 10-K is not a second fact
    assert facts[("revenue", 2025)]["accession_number"] == K25
    assets = facts[("total_assets", 2026)]
    assert assets["value"] == 206_000 and assets["period_start"] is None and assets["period_end"] == FY26[1]


def test_tag_variations_and_the_larger_of_two_revenue_tags():
    other = _facts(RevenueFromContractWithCustomerExcludingAssessedTax=[_f(FY25, 5_000, K25, 2025)])
    assert _by(select_facts(other))[("revenue", 2025)]["xbrl_tag"] == \
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    both = _facts(Revenues=[_f(FY25, 5_400, K25, 2025)],
                  RevenueFromContractWithCustomerExcludingAssessedTax=[_f(FY25, 5_000, K25, 2025)])
    result = select_facts(both)
    assert _by(result)[("revenue", 2025)]["value"] == 5_400 and "several revenue tags" in result["notes"][0]
    software = _facts(Revenues=[_f(FY25, 5_000, K25, 2025)],
                      ResearchAndDevelopmentExpenseSoftwareExcludingAcquiredInProcessCost=[_f(FY25, 1_700, K25, 2025)])
    assert _by(select_facts(software))[("rd_expense", 2025)]["value"] == 1_700


def test_growth_and_ratios_are_computed_in_code():
    facts = _by(select_facts(_company()))
    revenue = facts[("revenue", 2026)]
    assert revenue["prior_fiscal_year"] == 2025 and revenue["prior_value"] == 130_000
    assert revenue["yoy_pct"] == 65.38 and revenue["yoy_change"] == 85_000
    margin = facts[("gross_margin_pct", 2026)]
    assert margin["value"] == 71.16 and margin["unit"] == "percent" and margin["derived"] is True
    assert margin["formula"] == "gross_profit / revenue * 100" and margin["prior_value"] == 75.0
    assert margin["yoy_change"] == -3.84                               # percentage points
    assert [i["concept"] for i in margin["inputs"]] == ["gross_profit", "revenue"]
    assert facts[("rd_pct_of_revenue", 2026)]["value"] == 8.6
    assert ("revenue", 2024) in facts and "yoy_pct" not in facts[("revenue", 2024)]     # no earlier year


def test_missing_concepts_are_reported_and_gross_profit_can_be_derived():
    result = select_facts(_company())
    assert {"fiscal_year": 2026, "concept": "net_income"} in result["missing"]
    assert {"fiscal_year": 2024, "concept": "gross_profit"} in result["missing"]
    derived = _facts(Revenues=[_f(FY25, 44_000, K25, 2025)], CostOfRevenue=[_f(FY25, 19_600, K25, 2025)])
    gross = _by(select_facts(derived))[("gross_profit", 2025)]
    assert gross["value"] == 24_400 and gross["derived"] is True and gross["xbrl_tag"] is None
    assert gross["formula"] == "revenue - cost of revenue" and gross["inputs"][1]["xbrl_tag"] == "us-gaap:CostOfRevenue"


def test_amendment_replaces_and_restatement_is_only_recorded():
    amended = _company()
    amended["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        _f(FY25, 131_000, "0001-25-000009", 2025, form="10-K/A", filed="2025-04-01"))
    revenue = _by(select_facts(amended))[("revenue", 2025)]
    assert revenue["value"] == 131_000 and revenue["amended"] is True and revenue["original_value"] == 130_000
    assert revenue["accession_number"] == "0001-25-000009" and revenue["form"] == "10-K/A"

    restated = _company()
    for row in restated["facts"]["us-gaap"]["Revenues"]["units"]["USD"]:
        if row["accn"] == K26 and row["end"] == FY25[1]:
            row["val"] = 120_000_000                                  # the FY2026 10-K recasts fiscal 2025
        elif row["end"] == FY25[1]:
            row["val"] = 130_000_000
        elif row["end"] == FY26[1] and row.get("fp") == "FY":
            row["val"] = 215_000_000
    facts = _by(select_facts(restated))
    assert facts[("revenue", 2025)]["value"] == 130_000_000            # the original stands
    assert facts[("revenue", 2025)]["restated_later"] == {"value": 120_000_000, "filed": "2026-02-25",
                                                         "accession_number": K26}
    growth = facts[("revenue", 2026)]
    assert growth["prior_value"] == 120_000_000 and growth["prior_basis"] == "as reported in the fiscal 2026 10-K"
    assert growth["yoy_pct"] == 79.17                                  # like-for-like, as the filing computes it


def test_rounding_differences_are_not_restatements():
    company = _facts(Revenues=[_f(FY25, 2_949_600_000, K25, 2025), _f(FY25, 2_950_000_000, K26, 2026),
                               _f(FY26, 3_586_000_000, K26, 2026)])
    assert "restated_later" not in _by(select_facts(company))[("revenue", 2025)]


def test_through_date_and_year_limit():
    assert {f["fiscal_year"] for f in select_facts(_company(), through="2025-06-30")["facts"]} == {2024, 2025}
    assert {f["fiscal_year"] for f in select_facts(_company(), years=1)["facts"]} == {2026}

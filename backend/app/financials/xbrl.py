"""
Annual financial facts from SEC XBRL (the Company Facts API) — selected and
derived in code. No model reads, chooses or computes a figure.

For one company's `companyfacts` JSON this module picks, for each fiscal year,
the value of seven concepts as the company's own 10-K reported it:

  revenue, gross profit, operating income, net income, R&D expense,
  operating cash flow, total assets

Rules
  - Fiscal year: the company's own. Each 10-K states its fiscal year (the `fy`
    of its facts) and covers one annual period; a value belongs to the fiscal
    year of the 10-K whose period it is — never to the calendar year.
  - Original values: the value comes from the original 10-K for that period.
    A 10-K/A for the same period that changes it replaces it (`amended`).
    A later 10-K that restates it as a comparative does not; the restated
    value is recorded next to it (`restated_later`).
  - Tag variations: each concept has an ordered list of us-gaap tags
    (Revenues, RevenueFromContractWithCustomerExcludingAssessedTax, …); the
    tag actually used is stored with the value. Two revenue tags with
    different values in one filing: the larger is total revenue.
  - Every fact keeps its XBRL tag, unit, period, accession number and form.

Derived metrics (computed here, stored with their formula and inputs)
  - year-over-year change of each concept, against the prior year as reported
    in the same 10-K when it gives one (like-for-like after a restatement),
    otherwise against the prior year's original value
  - gross margin, operating margin, net margin and R&D as a share of revenue,
    with their change in percentage points
  - gross profit as revenue minus cost of revenue when the filer tags no
    gross profit (marked `derived`)
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Tuple

# concept → us-gaap tags, in order of preference
CONCEPTS: Dict[str, Tuple[str, ...]] = {
    "revenue": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet"),
    "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss",),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "rd_expense": ("ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
                   "ResearchAndDevelopmentExpenseSoftwareExcludingAcquiredInProcessCost"),
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",
                            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
    "total_assets": ("Assets",),
}
# Only used to derive gross profit for filers that tag none
COST_OF_REVENUE = ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold")
INSTANT = frozenset({"total_assets"})          # balance-sheet values: a date, not a period
LABELS = {
    "revenue": "Revenue", "gross_profit": "Gross profit", "operating_income": "Operating income",
    "net_income": "Net income", "rd_expense": "Research and development expense",
    "operating_cash_flow": "Net cash provided by operating activities", "total_assets": "Total assets",
    "gross_margin_pct": "Gross margin", "operating_margin_pct": "Operating margin", "net_margin_pct": "Net margin",
    "rd_pct_of_revenue": "R&D as a share of revenue",
}
# ratio → (numerator, denominator)
RATIOS = {
    "gross_margin_pct": ("gross_profit", "revenue"),
    "operating_margin_pct": ("operating_income", "revenue"),
    "net_margin_pct": ("net_income", "revenue"),
    "rd_pct_of_revenue": ("rd_expense", "revenue"),
}
ANNUAL_FORMS = ("10-K", "10-K/A")
_MIN_DAYS, _MAX_DAYS = 340, 380                 # a 52- or 53-week fiscal year
RESTATEMENT_MIN_USD = 1_000_000


def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _is_annual(fact: Dict[str, Any]) -> bool:
    return "start" in fact and _MIN_DAYS <= _days(fact["start"], fact["end"]) <= _MAX_DAYS


def _usd(company_facts: Dict[str, Any], tag: str) -> List[Dict[str, Any]]:
    return company_facts.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {}).get("USD", [])


def annual_reports(company_facts: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The 10-K and 10-K/A filings in the facts, each with the fiscal year it reports.

    A filing's fiscal period is the latest annual period among its facts (it also carries
    the prior years as comparatives); its fiscal year is the `fy` the filing itself declares.
    """
    by_accession: Dict[str, Dict[str, Any]] = {}
    for body in company_facts.get("facts", {}).get("us-gaap", {}).values():
        for fact in body.get("units", {}).get("USD", []):
            if fact.get("form") not in ANNUAL_FORMS or not _is_annual(fact):
                continue
            rep = by_accession.setdefault(fact["accn"], {
                "accession_number": fact["accn"], "form": fact["form"], "filed": fact["filed"],
                "fiscal_year": fact.get("fy"), "period_start": fact["start"], "period_end": fact["end"]})
            if fact["end"] > rep["period_end"]:
                rep["period_start"], rep["period_end"] = fact["start"], fact["end"]
    return sorted(by_accession.values(), key=lambda r: (r["period_end"], r["filed"]))


def fiscal_years(company_facts: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One entry per fiscal year: its period, the original 10-K, any amendments and the later 10-Ks."""
    reports = annual_reports(company_facts)
    years: List[Dict[str, Any]] = []
    for end in sorted({r["period_end"] for r in reports}):
        same = sorted((r for r in reports if r["period_end"] == end), key=lambda r: r["filed"])
        originals = [r for r in same if r["form"] == "10-K"]
        if not originals:
            continue
        original = originals[0]
        years.append({
            "fiscal_year": original["fiscal_year"], "period_start": original["period_start"], "period_end": end,
            "original": original,
            "amendments": [r for r in same if r["form"] == "10-K/A" and r["filed"] >= original["filed"]],
            "later": [r for r in reports if r["form"] == "10-K" and r["period_end"] > end],
        })
    return years


def _value_in(company_facts: Dict[str, Any], tags: Tuple[str, ...], accession: str, period_end: str,
              instant: bool) -> List[Tuple[str, Dict[str, Any]]]:
    """(tag, fact) for each of the tags the filing reports for the period, in preference order."""
    found = []
    for tag in tags:
        for fact in _usd(company_facts, tag):
            if fact["accn"] != accession or fact["end"] != period_end:
                continue
            if ("start" not in fact) if instant else _is_annual(fact):
                found.append((tag, fact))
                break
    return found


def _pick(concept: str, found: List[Tuple[str, Dict[str, Any]]]) -> Optional[Tuple[str, Dict[str, Any], Optional[str]]]:
    """The tag and fact to use, and a note when the choice was not simply the first tag."""
    if not found:
        return None
    if concept == "revenue" and len({f["val"] for _, f in found}) > 1:
        tag, fact = max(found, key=lambda tf: tf[1]["val"])            # total revenue is the largest
        others = ", ".join(f"{t} {f['val']:,}" for t, f in found if t != tag)
        return tag, fact, f"several revenue tags; took the largest ({tag}); others: {others}"
    return found[0][0], found[0][1], None


def select_facts(company_facts: Dict[str, Any], through: Optional[str] = None, years: int = 6) -> Dict[str, Any]:
    """The company's annual facts and derived metrics.

    through: ignore fiscal years ending after this ISO date (the corpus's latest 10-K);
    years: how many fiscal years to keep, counting back from the latest.
    Returns {"facts": [...], "missing": [{fiscal_year, concept}], "notes": [...]}.
    """
    all_years = [y for y in fiscal_years(company_facts) if not through or y["period_end"] <= through]
    kept = all_years[-years:]
    facts: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []
    notes: List[str] = []
    by_year: Dict[int, Dict[str, Dict[str, Any]]] = {}

    for fy in kept:
        accession, end = fy["original"]["accession_number"], fy["period_end"]
        row: Dict[str, Dict[str, Any]] = {}
        for concept, tags in CONCEPTS.items():
            instant = concept in INSTANT
            picked = _pick(concept, _value_in(company_facts, tags, accession, end, instant))
            fact: Optional[Dict[str, Any]] = None
            if picked:
                tag, source, note = picked
                if note:
                    notes.append(f"fiscal {fy['fiscal_year']} {concept}: {note}")
                fact = {
                    "concept": concept, "value": source["val"], "unit": "USD", "xbrl_tag": f"us-gaap:{tag}",
                    "accession_number": accession, "form": "10-K", "filed": fy["original"]["filed"],
                    "amended": False, "derived": False,
                }
                # A 10-K/A for the same period that changes the value replaces it
                for amendment in fy["amendments"]:
                    changed = [f for t, f in _value_in(company_facts, (tag,), amendment["accession_number"], end, instant)
                               if f["val"] != fact["value"]]
                    if changed:
                        fact.update(original_value=source["val"], value=changed[0]["val"], amended=True,
                                    accession_number=amendment["accession_number"], form="10-K/A",
                                    filed=amendment["filed"])
                # A later 10-K that restates it as a comparative is recorded, not applied. A difference
                # under $1 million is rounding (a filer moving from thousands to millions), not a restatement
                for later in reversed(fy["later"]):
                    restated = [f for t, f in _value_in(company_facts, (tag,), later["accession_number"], end, instant)
                                if abs(f["val"] - fact["value"]) >= RESTATEMENT_MIN_USD]
                    if restated:
                        fact["restated_later"] = {"value": restated[0]["val"], "filed": later["filed"],
                                                  "accession_number": later["accession_number"]}
                        break
            elif concept == "gross_profit" and "revenue" in row:
                cost = _value_in(company_facts, COST_OF_REVENUE, accession, end, False)
                if cost:
                    cost_tag, cost_fact = cost[0]
                    fact = {
                        "concept": concept, "value": row["revenue"]["value"] - cost_fact["val"], "unit": "USD",
                        "xbrl_tag": None, "accession_number": accession, "form": "10-K",
                        "filed": fy["original"]["filed"], "amended": False, "derived": True,
                        "formula": "revenue - cost of revenue",
                        "inputs": [{"concept": "revenue", "value": row["revenue"]["value"],
                                    "xbrl_tag": row["revenue"]["xbrl_tag"]},
                                   {"concept": "cost_of_revenue", "value": cost_fact["val"],
                                    "xbrl_tag": f"us-gaap:{cost_tag}"}],
                    }
            if fact is None:
                missing.append({"fiscal_year": fy["fiscal_year"], "concept": concept})
                continue
            fact.update(label=LABELS[concept], fiscal_year=fy["fiscal_year"], fiscal_period="FY",
                        period_start=None if instant else fy["period_start"], period_end=end)
            row[concept] = fact
        by_year[fy["fiscal_year"]] = row

    # ── derived metrics ──────────────────────────────────────────────────────
    ordered = sorted(by_year)
    for i, year in enumerate(ordered):
        row, fy = by_year[year], next(y for y in kept if y["fiscal_year"] == year)
        prior_year = ordered[i - 1] if i and ordered[i - 1] == year - 1 else None
        prior_row = by_year.get(prior_year, {}) if prior_year is not None else {}
        prior_fy = next((y for y in kept if y["fiscal_year"] == prior_year), None)
        for concept, fact in list(row.items()):
            # Prior year as this 10-K reports it (like-for-like); else the prior year's own original value
            prior_value, basis = None, None
            if prior_fy is not None and fact.get("xbrl_tag") and not fact["derived"]:
                tag = (fact["xbrl_tag"].split(":", 1)[1],)
                same_filing = _value_in(company_facts, tag, fy["original"]["accession_number"],
                                        prior_fy["period_end"], concept in INSTANT)
                if same_filing:
                    prior_value, basis = same_filing[0][1]["val"], f"as reported in the fiscal {year} 10-K"
            if prior_value is None and concept in prior_row:
                prior_value, basis = prior_row[concept]["value"], f"from the fiscal {prior_year} 10-K"
            if prior_value:
                fact.update(prior_fiscal_year=prior_year, prior_value=prior_value, prior_basis=basis,
                            yoy_change=fact["value"] - prior_value,
                            yoy_pct=round((fact["value"] / prior_value - 1) * 100, 2) if prior_value > 0 else None)
        for ratio, (num, den) in RATIOS.items():
            if num not in row or den not in row or not row[den]["value"]:
                continue
            value = round(row[num]["value"] / row[den]["value"] * 100, 2)
            derived = {
                "concept": ratio, "label": LABELS[ratio], "value": value, "unit": "percent", "xbrl_tag": None,
                "fiscal_year": year, "fiscal_period": "FY", "period_start": fy["period_start"],
                "period_end": fy["period_end"], "accession_number": fy["original"]["accession_number"],
                "form": "10-K", "filed": fy["original"]["filed"], "amended": False, "derived": True,
                "formula": f"{num} / {den} * 100",
                "inputs": [{"concept": c, "value": row[c]["value"], "xbrl_tag": row[c]["xbrl_tag"]} for c in (num, den)],
            }
            # change in percentage points, on the same like-for-like basis as the inputs' own changes
            prior_num, prior_den = row[num].get("prior_value"), row[den].get("prior_value")
            if prior_num is not None and prior_den:
                prior_ratio = round(prior_num / prior_den * 100, 2)
                derived.update(prior_fiscal_year=row[den].get("prior_fiscal_year"), prior_value=prior_ratio,
                               prior_basis=row[den].get("prior_basis"), yoy_change=round(value - prior_ratio, 2))
            row[ratio] = derived
        facts.extend(row.values())
    return {"facts": facts, "missing": missing, "notes": notes}

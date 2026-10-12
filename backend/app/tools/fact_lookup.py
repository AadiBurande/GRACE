"""
Structured facts answered with fixed queries — no generated Cypher, no figure
computed or formatted by a model.

Two kinds of fact live in the graph with their sources:

  financial   annual figures from SEC XBRL (scripts/build_financial_facts.py):
              revenue, gross profit, operating income, net income, R&D expense,
              operating cash flow, total assets, and the metrics derived from them
              in code (year-over-year change, margins, R&D as a share of revenue)
  auditor     the auditor of record of each fiscal year, from the audit report's
              signature (scripts/build_auditors.py)

  relationship  a company's segments, product-line revenue, major customers,
              suppliers and named competitors, from its latest annual report
              (scripts/build_relationships.py; wording and rows in relationship_lookup.py)

A question (or sub-question) that asks for such a fact about named companies is
recognised from its wording; the rows come back with the fiscal year, period,
source and accession number, and every number already formatted. A figure for a
region or an end market is in none of these and is left to the filing text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from app.tools import relationship_lookup as rl
from app.tools.leadership_query import companies_in

FINANCIAL_REL, AUDITOR_REL = "REPORTED_METRIC", "AUDITED_BY"

# concept → wording that asks for it (matched on the lower-cased question)
_CONCEPT_CUES: List[Tuple[str, str]] = [
    ("gross_margin_pct", r"\bgross margins?\b"),
    ("gross_profit", r"\bgross profits?\b"),
    ("operating_margin_pct", r"\boperating margins?\b"),
    ("operating_income", r"\boperating (?:income|profit|loss)\b|\bincome from operations\b"),
    ("net_margin_pct", r"\bnet (?:profit )?margins?\b|\bprofit margins?\b"),
    ("net_income", r"\bnet (?:income|loss|profit|earnings)\b|\bprofitab\w+|\bbottom line\b|\bearnings\b"),
    ("rd_expense", r"\br&d\b|\bresearch (?:and|&) development\b"),
    ("operating_cash_flow", r"\boperating cash flows?\b|\bcash (?:flows? )?(?:from|provided by|generated (?:by|from)) operat"),
    ("total_assets", r"\btotal assets\b"),
    ("revenue", r"\brevenues?\b|\bnet sales\b|\btotal sales\b|\btop line\b"),
]
_SHARE_OF_REVENUE = re.compile(
    r"(?:share|percent(?:age)?|portion|proportion|%) of (?:its |their |the company's |total |net )*(?:revenues?|sales)"
    r"|as a (?:share|percent(?:age)?|proportion) of|relative to (?:its |their )?(?:revenues?|sales)")
# A figure for part of the business is not in the consolidated facts
_PARTIAL = re.compile(
    r"\bsegments?\b|\bdivisions?\b|\bbusiness units?\b|\bproduct lines?\b|\bend markets?\b|\bcustomers?\b|"
    r"\bdistributors?\b|\bgeograph\w*|\bregions?\b|\bby country\b|\blicens\w+|\bper share\b|\beps\b")
_GROWTH = re.compile(
    r"\bgr[eo]w\w*|\bincreas\w+|\bdecreas\w+|\bchang\w+|\bris(?:e|es|en|ing)\b|\brose\b|\bf[ae]ll\w*|\bdeclin\w+|"
    r"\bdrop\w*|\bcompar\w+|\bversus\b|\bvs\.?\b|\byear[- ]over[- ]year\b|\byoy\b|\bfaster\b|\bslower\b|\btrend\w*|"
    r"\bmov(?:e|ed|ing)\b|\bget back\b|\brecover\w*")
_SEVERAL_YEARS = re.compile(
    r"\b(?:last|past|previous|over the)\s+(?:(two|three|four|five|six|\d)\s+)?(?:fiscal\s+)?years\b|"
    r"\b(two|three|four|five|six)[- ]year\b|\beach (?:fiscal )?year\b|\bby year\b|\bover time\b|\btrend\w*")
_WORD_NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_YEAR = re.compile(r"(?<![\d$,.])(20[1-3]\d)(?![\d,]|\.\d)")
_YEAR_RANGE = re.compile(r"\b(?:from|between)\s+(?:fiscal\s+(?:year\s+)?)?(20[1-3]\d)\s+(?:to|and|through)\s+"
                         r"(?:fiscal\s+(?:year\s+)?)?(20[1-3]\d)\b")
_AUDITOR = re.compile(r"\bauditors?\b|\baudit(?:s|ed|ing)\b|\baudit firm\b|\baccounting firm\b|\bindependent registered\b")
_AUDIT_OTHER = re.compile(r"\baudit committee\b|\binternal audit\b|\baudit fees?\b|\bcritical audit matter")
# A sub-question that asks why, not how much, belongs to the filing text
NARRATIVE = re.compile(r"\bwhy\b|\bexplain\w*|\breasons?\b|\bbecause\b|\bdr[io]ve[ns]?\b|\bdrivers?\b|\bstrateg\w+|"
                       r"\brisks?\b|\boutlook\b|\bexpect\w*|\bplans?\b|\battribut\w+")


@dataclass
class FactIntent:
    kind: str                                   # "financial" | "auditor" | "relationship"
    tickers: List[str]
    concepts: List[str] = field(default_factory=list)
    years: List[int] = field(default_factory=list)      # fiscal years named; empty = the latest
    span: int = 1                               # how many of the latest fiscal years, when none is named
    growth: bool = False
    relation: str = ""                          # relationship lookups: segment, product_line, customer, …
    reverse: bool = False                       # … asked from the other end: "which companies name X as …"
    org_ids: List[str] = field(default_factory=list)    # external organisations named (reverse lookups)
    both: bool = False                          # "… do both A and B name": what the companies have in common

    @property
    def rel_type(self) -> str:
        if self.kind == "relationship":
            return rl.REL_TYPES[self.relation]
        return FINANCIAL_REL if self.kind == "financial" else AUDITOR_REL


def detect_fact_intent(question: str, context: str = "") -> Optional[FactIntent]:
    """The structured fact a question asks for, or None (it is then answered as before)."""
    q = question.lower()
    tickers = companies_in(question) or companies_in(context)[:1]
    relation = rl.detect_relation(question)
    if relation in (rl.SEGMENT, rl.PRODUCT) and any(
            re.search(cue, q) for concept, cue in _CONCEPT_CUES if concept != "revenue"):
        relation = None                         # a segment's margin or profit: only its revenue is stored
    if relation and not (_AUDITOR.search(q) and not _AUDIT_OTHER.search(q)):
        organisations = rl.organisations_in(question)
        if tickers or organisations:
            from app.tools.leadership_query import _companies

            refs = {c.ticker: c for c in _companies()}
            names = [n for _, n in organisations] + [a for t in tickers for a in refs[t].aliases]
            reverse = rl.is_reverse(question, names)
            if tickers or reverse:
                return FactIntent("relationship", tickers, years=sorted({int(y) for y in rl._YEAR.findall(question)}),
                                  growth=bool(rl._GROWTH.search(q)), relation=relation, reverse=reverse,
                                  org_ids=[i for i, _ in organisations] if reverse else [],
                                  both=bool(rl._BOTH.search(q)))
    if not tickers:
        return None
    if _AUDITOR.search(q) and not _AUDIT_OTHER.search(q):
        return FactIntent("auditor", tickers)

    concepts = [c for c, cue in _CONCEPT_CUES if re.search(cue, q)]
    if not concepts or _PARTIAL.search(q):
        return None
    if _SHARE_OF_REVENUE.search(q):
        # "R&D as a share of revenue": the ratio is asked, revenue is only its base
        if "rd_expense" in concepts:
            concepts = [c for c in concepts if c != "revenue"] + ["rd_pct_of_revenue"]
        for base, ratio in (("gross_profit", "gross_margin_pct"), ("operating_income", "operating_margin_pct"),
                            ("net_income", "net_margin_pct")):
            if base in concepts and ratio not in concepts:
                concepts = [c for c in concepts if c != "revenue"] + [ratio]
    # A margin is read next to the profit and revenue it is made of
    for ratio, base in (("gross_margin_pct", "gross_profit"), ("operating_margin_pct", "operating_income"),
                        ("net_margin_pct", "net_income"), ("rd_pct_of_revenue", "rd_expense")):
        if ratio in concepts and base not in concepts:
            concepts.append(base)
    concepts = list(dict.fromkeys(concepts))

    years = sorted({int(y) for y in _YEAR.findall(question)})
    for start, end in _YEAR_RANGE.findall(q):
        if 0 < int(end) - int(start) <= 6:
            years = sorted(set(years) | set(range(int(start), int(end) + 1)))
    span = 1
    several = _SEVERAL_YEARS.search(q)
    if several and not years:
        n = several.group(1) or several.group(2)
        span = _WORD_NUMBERS.get(n, int(n) if n and n.isdigit() else 3)
    return FactIntent("financial", tickers, concepts, years, max(1, min(span, 6)), bool(_GROWTH.search(q)))


# ── queries ───────────────────────────────────────────────────────────────────

_FINANCIAL_QUERY = """
MATCH (c:Company)-[r:REPORTED_METRIC]->(:Metric)
WHERE c.ticker IN $tickers AND r.concept IN $concepts
RETURN c.ticker AS ticker, c.name AS company, r.concept AS concept, r.label AS label,
       r.fiscal_year AS fiscal_year, r.period_start AS period_start, r.period_end AS period_end,
       r.value AS value, r.unit AS unit, r.xbrl_tag AS xbrl_tag, r.accession_number AS accession_number,
       r.form AS form, r.source_document_id AS source_document_id,
       r.comparative_in_document_id AS comparative_in_document_id, r.derived AS derived, r.formula AS formula,
       r.prior_fiscal_year AS prior_fiscal_year, r.prior_value AS prior_value, r.prior_basis AS prior_basis,
       r.yoy_pct AS yoy_pct, r.yoy_change AS yoy_change, r.amended AS amended,
       r.restated_later_value AS restated_later_value
ORDER BY c.ticker, r.fiscal_year DESC
LIMIT 600
"""
_AUDITOR_QUERY = """
MATCH (c:Company)-[r:AUDITED_BY]->(a)
WHERE c.ticker IN $tickers
RETURN c.ticker AS ticker, c.name AS company, a.name AS auditor, r.fiscal_year AS fiscal_year, r.period AS period,
       r.auditor_since AS auditor_since, r.accession_number AS accession_number,
       r.source_document_id AS source_document_id, r.section AS section
ORDER BY c.ticker, r.fiscal_year
LIMIT 100
"""


def fact_query(intent: FactIntent) -> Tuple[str, Dict[str, Any]]:
    if intent.kind == "auditor":
        return _AUDITOR_QUERY, {"tickers": intent.tickers}
    if intent.kind == "relationship":
        return rl.relationship_query(intent.relation, intent.tickers, intent.reverse, intent.org_ids)
    return _FINANCIAL_QUERY, {"tickers": intent.tickers, "concepts": intent.concepts}


# ── formatting (every figure is written here, from the stored value) ──────────

def money(value: float) -> str:
    """$5,995.4 million ($6.00 billion) — both forms, so neither has to be worked out by a reader."""
    sign = "-" if value < 0 else ""
    v = abs(value)
    text = f"{sign}${v / 1e6:,.1f} million"
    if v >= 1e9:
        text += f" ({sign}${v / 1e9:,.2f} billion)"
    return text


def _pct(value: float, signed: bool = False) -> str:
    return f"{value:+.1f}%" if signed else f"{value:.1f}%"


def _value_text(row: Dict[str, Any]) -> str:
    if row["unit"] == "percent":
        return _pct(row["value"])
    text = money(row["value"])
    if row["concept"] in ("net_income", "operating_income") and row["value"] < 0:
        text += " (a loss)"
    return text


def _change_text(row: Dict[str, Any]) -> Optional[str]:
    if row.get("prior_value") is None or row.get("prior_fiscal_year") is None:
        return None
    prior_year = f"fiscal {row['prior_fiscal_year']}"
    basis = f", {row['prior_basis']}" if row.get("prior_basis") else ""
    if row["unit"] == "percent":
        return (f"{row['yoy_change']:+.1f} percentage points (from {_pct(row['prior_value'])} in {prior_year})")
    prior = money(row["prior_value"])
    if row.get("yoy_pct") is None:              # from a loss: a percentage would mislead
        return f"{money(row['yoy_change'])} (from {prior} in {prior_year}{basis})"
    return f"{_pct(row['yoy_pct'], signed=True)} (from {prior} in {prior_year}{basis})"


def _source_text(row: Dict[str, Any]) -> str:
    filing = f"Form {row.get('form') or '10-K'} accession {row['accession_number']}"
    if row.get("derived"):
        return f"computed in code ({row.get('formula')}) from SEC XBRL values in {filing}"
    return f"SEC XBRL {row['xbrl_tag']} in {filing}" + (" (as amended)" if row.get("amended") else "")


def _select_years(rows: List[Dict[str, Any]], intent: FactIntent) -> List[Dict[str, Any]]:
    """Per company: the fiscal years named, or the latest `span` years it has."""
    kept: List[Dict[str, Any]] = []
    for ticker in intent.tickers:
        own = [r for r in rows if r["ticker"] == ticker]
        available = sorted({r["fiscal_year"] for r in own}, reverse=True)
        wanted = [y for y in intent.years if y in available] if intent.years else available[:intent.span]
        if intent.years and not wanted:
            wanted = available[:1]              # the year asked for is outside the facts: show the latest, labelled
        kept += [r for r in own if r["fiscal_year"] in wanted]
    return kept


def financial_records(rows: List[Dict[str, Any]], intent: FactIntent) -> List[Dict[str, Any]]:
    """Evidence records, one per company, metric and fiscal year, then code-made comparisons."""
    order = {c: i for i, c in enumerate(intent.concepts)}
    tickers = {t: i for i, t in enumerate(intent.tickers)}
    rows = sorted(_select_years(rows, intent),
                  key=lambda r: (tickers[r["ticker"]], order.get(r["concept"], 99), -r["fiscal_year"]))
    records: List[Dict[str, Any]] = []
    for row in rows:
        period = (f"as of {row['period_end']}" if not row.get("period_start")
                  else f"{row['period_start']} to {row['period_end']}")
        record: Dict[str, Any] = {
            "company": row["company"], "metric": row["label"], "fiscal_year": row["fiscal_year"], "period": period,
            "value": _value_text(row),
        }
        change = _change_text(row)
        if change:
            record["change_from_prior_year"] = change
        if row.get("restated_later_value") is not None and row["unit"] == "USD":
            record["later_restated_to"] = money(row["restated_later_value"])
        record["source"] = _source_text(row)
        document = row.get("source_document_id") or row.get("comparative_in_document_id")
        if document:
            record["source_document_id"] = document
        records.append(record)

    # Several companies: say which is highest, so that no reader has to compare the figures
    if len(intent.tickers) > 1:
        for concept in intent.concepts:
            latest = {}
            for row in rows:
                if row["concept"] == concept:
                    latest.setdefault(row["ticker"], row)
            if len(latest) < 2:
                continue
            ranked = sorted(latest.values(), key=lambda r: -r["value"])
            label = ranked[0]["label"]
            records.append({"comparison": f"{label}, highest first — " + "; ".join(
                f"{r['company']} {_value_text(r)} in fiscal {r['fiscal_year']}" for r in ranked)})
            changes = [r for r in ranked if r["unit"] == "USD" and r.get("yoy_pct") is not None]
            if intent.growth and len(changes) >= 2:
                changes.sort(key=lambda r: -r["yoy_pct"])
                records.append({"comparison": f"{label}, change from the prior year, highest first — " + "; ".join(
                    f"{r['company']} {_pct(r['yoy_pct'], signed=True)} in fiscal {r['fiscal_year']}" for r in changes)})
    return records


def auditor_records(rows: List[Dict[str, Any]], intent: FactIntent) -> List[Dict[str, Any]]:
    """One record per company and fiscal year, then the change of auditor when there was one."""
    records: List[Dict[str, Any]] = []
    for ticker in intent.tickers:
        own = sorted((r for r in rows if r["ticker"] == ticker), key=lambda r: int(r["fiscal_year"]))
        for row in own:
            record = {"company": row["company"], "auditor": row["auditor"], "fiscal_year": row["fiscal_year"],
                      "period_ended": row.get("period")}
            if row.get("auditor_since"):
                record["auditor_since"] = row["auditor_since"]
            record["source"] = (f"signature of the {row.get('section') or 'audit report'} in Form 10-K accession "
                                f"{row['accession_number']}")
            if row.get("source_document_id"):
                record["source_document_id"] = row["source_document_id"]
            records.append(record)
        firms = list(dict.fromkeys(r["auditor"] for r in own))
        if len(firms) > 1:
            steps = [f"{r['auditor']} (fiscal {r['fiscal_year']})" for r in own]
            records.append({"company": own[0]["company"],
                            "auditor_change": "changed auditor: " + " then ".join(dict.fromkeys(steps))})
        elif own:
            records.append({"company": own[0]["company"],
                            "auditor_change": f"no change of auditor across fiscal "
                                              f"{own[0]['fiscal_year']}–{own[-1]['fiscal_year']}"
                            if len(own) > 1 else "only one fiscal year on record"})
    return records


def fact_records(rows: List[Dict[str, Any]], intent: FactIntent) -> List[Dict[str, Any]]:
    if intent.kind == "relationship":
        return rl.relationship_records(rows, intent.relation, intent.tickers, intent.reverse, intent.years,
                                       intent.growth, intent.both)
    return auditor_records(rows, intent) if intent.kind == "auditor" else financial_records(rows, intent)

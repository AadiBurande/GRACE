"""
Business relationships answered with fixed queries: a company's segments, product-line
revenue, major customers, suppliers and named competitors (scripts/build_relationships.py).

Like the figure lookup (fact_lookup.py): the question's wording says which relationship and
which companies; the rows come back with the fiscal year, period and source of each fact, and
every number is formatted here. Two directions:

  forward   "Who are NVIDIA's competitors?"          — what the company's own filing reports
  reverse   "Which companies name TSMC as a foundry?" — whose filings report that organisation

A question that asks why, or what the filing says about a risk, is left to the filing text.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

RECORDS_PATH = Path(__file__).resolve().parents[3] / "data" / "metadata" / "business_relationships.json"

SEGMENT, PRODUCT, CUSTOMER, SUPPLIER, COMPETITOR = "segment", "product_line", "customer", "supplier", "competitor"
REL_TYPES = {SEGMENT: "HAS_SEGMENT", PRODUCT: "HAS_PRODUCT_LINE", CUSTOMER: "HAS_CUSTOMER",
             SUPPLIER: "HAS_SUPPLIER", COMPETITOR: "COMPETES_WITH"}

_MONEY = r"revenues?|sales|how much|share|percent|%|largest|biggest|contribut\w+|generat\w+|account\w* for|breakdown|split|mix"
# relation → wording that asks for it (matched on the lower-cased question, in this order)
_CUES: List[Tuple[str, str]] = [
    (SUPPLIER, r"\bsuppliers?\b|\bfoundr(?:y|ies)\b|\bcontract manufacturers?\b|\bsubcontractors?\b|\bvendors?\b|"
               r"\bwho (?:makes|manufactures|fabricates|builds|assembles|packages|supplies)\b|"
               r"\b(?:manufactur|fabricat|suppl|produc|assembl)\w* (?:by|for it by)\b|\bsource[sd]? (?:from|its)\b|"
               r"\b(?:rel(?:y|ies)|depends?) on\b[^?]{0,60}\b(?:manufactur|fabricat|wafer|foundr|assembl|suppl)"),
    (COMPETITOR, r"\bcompetitors?\b|\bcompet(?:e|es|ing) (?:with|against)\b|\brivals?\b|\bcompetition from\b"),
    (CUSTOMER, r"\bcustomers?\b|\bdistributors?\b|\bwho buys\b|\bsells? (?:to|its \w+ to)\b|\bcustomer concentration\b"),
    (SEGMENT, r"\b(?:reportable |operating |business )?segments?\b|\bdivisions?\b|\bbusiness units?\b"),
    (PRODUCT, rf"\b(?:product lines?|product categor\w+|product famil\w+|products?)\b[^?]*\b(?:{_MONEY})|"
              rf"\b(?:{_MONEY})\b[^?]*\b(?:product lines?|product categor\w+|by product|from (?:\w+ ){{0,3}}products?)\b"),
]
_GROWTH = re.compile(r"\bgr[eo]w\w*|\bincreas\w+|\bdecreas\w+|\bchang\w+|\brose\b|\bf[ae]ll\w*|\bdeclin\w+|\bcompar\w+|"
                     r"\bversus\b|\bvs\.?\b|\byear[- ]over[- ]year\b|\byoy\b|\bfaster\b|\bfastest\b|\btrend\w*|\bprior year\b")
_YEAR = re.compile(r"(?<![\d$,.])(20[1-3]\d)(?![\d,]|\.\d)")
_BOTH = re.compile(r"\bboth\b|\bin common\b|\bshare[sd]?\b|\bsame\b|\boverlap\w*")
_REVERSE_VERB = (r"(?:name[sd]?|list(?:s|ed)?|cite[sd]?|identif\w+|report(?:s|ed)?|use[sd]?|rel(?:y|ies|ied) on|"
                 r"depend(?:s|ed)? on|compet(?:e|es|ed) (?:with|against)|sell(?:s)? to|sold to|buy(?:s)? from|"
                 r"purchase[sd]? from|supplied by|manufactured by|made by|customers? of|suppliers? (?:of|to)|"
                 r"competitors? (?:of|to))")
_WHICH_COMPANIES = re.compile(r"\b(?:which|what|how many)\s+(?:\w+\s+){0,3}?(?:compan(?:y|ies)|firms?|chipmakers?|filers?)\b|"
                              r"\bwho (?:else )?(?:names|lists|uses|relies on|competes with)\b")


@lru_cache(maxsize=1)
def _organisations() -> Dict[str, Tuple[str, str]]:
    """Name as written (lower case) → (node id, name), for the external organisations in the records."""
    try:
        records = json.loads(RECORDS_PATH.read_text(encoding="utf-8"))["records"]
    except (OSError, ValueError, KeyError):
        return {}
    found: Dict[str, Tuple[str, str]] = {}
    for r in records:
        if r.get("target_id") and not r.get("target_ticker") and r["kind"] in (CUSTOMER, SUPPLIER, COMPETITOR):
            found.setdefault(r["name"].lower(), (r["target_id"], r["name"]))
            for alias in r.get("also_written") or []:
                found.setdefault(alias.lower(), (r["target_id"], r["name"]))
    return found


def organisations_in(question: str) -> List[Tuple[str, str]]:
    """External organisations the question names: [(node id, name)], longest names first."""
    hits: List[Tuple[int, str, str]] = []
    for written, (node_id, name) in _organisations().items():
        if len(written) < 3:
            continue
        flags = 0 if len(written) <= 4 else re.IGNORECASE          # "TSMC", "ASML" as written
        m = re.search(rf"(?<![\w-]){re.escape(written if flags else name)}(?:'s|’s)?(?![\w-])", question, flags)
        if m:
            hits.append((m.start(), node_id, name))
    seen, out = set(), []
    for _, node_id, name in sorted(hits):
        if node_id not in seen:
            seen.add(node_id)
            out.append((node_id, name))
    return out


def detect_relation(question: str) -> Optional[str]:
    q = question.lower()
    for relation, cue in _CUES:
        if re.search(cue, q):
            return relation
    return None


def is_reverse(question: str, names: List[str]) -> bool:
    """True when the question asks whose filings report the named organisation, not what it reports."""
    if not names or not _WHICH_COMPANIES.search(question.lower()):
        return False
    alternatives = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return bool(re.search(rf"{_REVERSE_VERB}\s+(?:the\s+)?(?:{alternatives})\b|(?:{alternatives})(?:'s|’s)?\s+as\s+"
                          rf"(?:an?\s+|its\s+|their\s+|one of (?:its|their)\s+)?(?:main\s+|key\s+|major\s+)?"
                          rf"(?:competitor|customer|supplier|foundry|rival|vendor)", question, re.IGNORECASE))


# ── queries ───────────────────────────────────────────────────────────────────

_RETURN = """
RETURN c.ticker AS ticker, c.name AS company, t.name AS name, t.ticker AS target_ticker, properties(r) AS props
ORDER BY c.ticker, r.fiscal_year DESC
LIMIT 400
"""


def relationship_query(relation: str, tickers: List[str], reverse: bool, org_ids: List[str]) -> Tuple[str, Dict[str, Any]]:
    rel = REL_TYPES[relation]
    if reverse:
        return (f"MATCH (c:Company)-[r:{rel}]->(t) WHERE t.ticker IN $tickers OR t.id IN $org_ids" + _RETURN,
                {"tickers": tickers, "org_ids": org_ids})
    return f"MATCH (c:Company)-[r:{rel}]->(t) WHERE c.ticker IN $tickers" + _RETURN, {"tickers": tickers}


# ── formatting ────────────────────────────────────────────────────────────────

def money(value: float) -> str:
    text = f"${abs(value) / 1e6:,.1f} million"
    if abs(value) >= 1e9:
        text += f" (${abs(value) / 1e9:,.2f} billion)"
    return ("-" if value < 0 else "") + text


def _source(p: Dict[str, Any]) -> str:
    filing = f"Form 10-K accession {p.get('accession_number')}"
    if p.get("source") == "inline XBRL":
        return f"inline XBRL {p.get('xbrl_tag')}, member {p.get('xbrl_member')}, in {filing}"
    return f"{p.get('section') or 'text'} of {filing}" + (
        f"; share also tagged in XBRL ({p.get('xbrl_member')})" if p.get("confirmed_by_xbrl") else "")


def _short(quote: str, name: str, limit: int = 220) -> str:
    if len(quote) <= limit:
        return quote
    at = max(0, quote.lower().find(name.lower().split()[0]))
    start = max(0, at - limit // 3)
    return ("…" if start else "") + quote[start:start + limit].strip() + "…"


def relationship_records(rows: List[Dict[str, Any]], relation: str, tickers: List[str], reverse: bool,
                         years: List[int], growth: bool, both: bool) -> List[Dict[str, Any]]:
    """Evidence records: first the lines a reader would otherwise have to work out (what two companies
    have in common, the customers in order of share, the segments largest first), then one per fact."""
    flat = [dict(r["props"], ticker=r["ticker"], company=r["company"], name=r["name"],
                 target_ticker=r.get("target_ticker")) for r in rows]
    records: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []
    order = sorted({r["ticker"] for r in flat}, key=lambda t: tickers.index(t) if t in tickers else 99)
    kept_by_company: Dict[str, List[Dict[str, Any]]] = {}
    for ticker in order:
        own = [r for r in flat if r["ticker"] == ticker]
        available = sorted({r["fiscal_year"] for r in own}, reverse=True)
        wanted = [y for y in years if y in available] or available[:2 if growth else 1]
        own = [r for r in own if r["fiscal_year"] in wanted]
        own.sort(key=lambda r: (-r["fiscal_year"], -(r.get("value") or 0), -(r.get("percent") or 0), r["name"]))
        kept_by_company[ticker] = own
        long_list = len(own) > 8
        for r in own:
            period = f"{r.get('period_start')} to {r['period_end']}" if r.get("period_start") else f"as of {r['period_end']}"
            record: Dict[str, Any] = {"company": r["company"], relation: r["name"], "fiscal_year": r["fiscal_year"]}
            if r.get("value") is not None:
                record["revenue"] = money(r["value"])
                if r.get("share_of_revenue_pct") is not None:
                    record["share_of_total_revenue"] = f"{r['share_of_revenue_pct']:.1f}%"
                if r.get("includes"):
                    record["is_the_sum_of"] = ", ".join(r["includes"])
                prior = next((p for p in flat if p["ticker"] == ticker and p["name"] == r["name"]
                              and p["fiscal_year"] == r["fiscal_year"] - 1 and p.get("value")), None)
                if prior and growth:
                    change = 100 * (r["value"] - prior["value"]) / prior["value"]
                    record["change_from_prior_year"] = f"{change:+.1f}% (from {money(prior['value'])} in fiscal {prior['fiscal_year']})"
            if r.get("percent") is not None:
                record["share"] = f"{r['percent']:g}% of {r.get('of') or 'revenue'}"
            if relation == CUSTOMER and r.get("named") is False:
                record["note"] = "the filing does not name this customer" + (" (a group of customers)" if r.get("group") else "")
            if r.get("detail"):
                record["supplies" if relation == SUPPLIER else "area"] = r["detail"]
            if r.get("target_ticker"):
                record["in_corpus_as"] = r["target_ticker"]
            record["period"] = period
            if r.get("quote") and not long_list:
                record["filing_says"] = _short(r["quote"], r["name"])
            record["source"] = _source(r)
            record["source_document_id"] = r.get("source_document_id")
            records.append(record)

        if relation == SEGMENT and own:
            latest = [r for r in own if r["fiscal_year"] == own[0]["fiscal_year"] and not r.get("includes")]
            line = (f"{own[0]['company']} segments in fiscal {own[0]['fiscal_year']}, largest first — "
                    + "; ".join(f"{r['name']} {money(r['value'])}" for r in latest))
            if own[0].get("segments_sum_to_revenue") is False:
                line += (". These do not add up to total revenue: the filing also reports amounts outside the "
                         "segments (corporate, other or eliminations)")
            summaries.append({"comparison": line})

        if relation == CUSTOMER and own:
            latest = [r for r in own if r["fiscal_year"] == own[0]["fiscal_year"]]
            shares = [r for r in latest if r.get("percent") is not None and (r.get("of") or "revenue") == "revenue"]
            single = sorted((r for r in shares if not r.get("group")), key=lambda r: -r["percent"])
            parts = [f"{r['name']} {r['percent']:g}%" for r in single]
            parts += [f"{r['name'].replace(' (not named in the filing)', '')} combined {r['percent']:g}%"
                      for r in shares if r.get("group")]
            named_only = [r["name"] for r in latest if r.get("percent") is None]
            if parts or named_only:
                line = f"{own[0]['company']} customers by share of revenue in fiscal {own[0]['fiscal_year']} — " + (
                    "; ".join(parts) or "no share stated")
                if named_only:
                    line += ". Also named as customers, without a share: " + ", ".join(named_only)
                summaries.append({"comparison": line})

    if reverse:
        named = sorted({r["name"] for r in flat})
        summaries.append({"comparison": f"filings that name {', '.join(named)} as a {relation.replace('_', ' ')}: "
                          + (", ".join(dict.fromkeys(r["company"] for r in flat)) or "none")})
    elif len(order) > 1 and relation in (CUSTOMER, SUPPLIER, COMPETITOR) and both:
        sets = [{r["name"] for r in kept_by_company[t]} for t in order]
        common = sorted(set.intersection(*sets)) if sets else []
        companies = [kept_by_company[t][0]["company"] for t in order if kept_by_company[t]]
        summaries.append({"comparison": f"named as a {relation} by all of {', '.join(companies)}: "
                          + (", ".join(common) if common else "none in their latest annual reports")})
        if common:
            # what was asked is what they share: the rows for everyone else are left out
            records = [r for r in records if r.get(relation) in common]
    return summaries + records

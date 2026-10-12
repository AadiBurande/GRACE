"""
Dimensional facts from a filing's inline XBRL — figures the company itself tagged by segment,
by product line and by customer.

The SEC Company Facts API (xbrl.py) carries only a company's consolidated figures. The
breakdowns live in the filing: every number in a 10-K's HTML is wrapped in an
<ix:nonFraction> tag that names its concept and a context, and the context says which
segment, product or customer the number is for:

    segment revenue     a revenue concept on us-gaap:StatementBusinessSegmentsAxis
    product revenue     a revenue concept on srt:ProductOrServiceAxis
    customer share      us-gaap:ConcentrationRiskPercentage on srt:MajorCustomersAxis, with the
                        benchmark it is a share of (revenue, accounts receivable)

No model and no network: the facts are read from the filing already on disk, and each keeps
its concept, member, period and the id of the tag it was read from.
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

REVENUE_CONCEPTS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
)
CONCENTRATION_CONCEPTS = ("ConcentrationRiskPercentage", "ConcentrationRiskPercentage1")
SEGMENT_AXIS, PRODUCT_AXIS, CUSTOMER_AXIS = "StatementBusinessSegmentsAxis", "ProductOrServiceAxis", "MajorCustomersAxis"
BENCHMARK_AXIS, CONSOLIDATION_AXIS = "ConcentrationRiskByBenchmarkAxis", "ConsolidationItemsAxis"
# Axes that only restate what the fact already is: a segment's revenue is still that segment's revenue
_NEUTRAL_AXES = {CONSOLIDATION_AXIS: {"OperatingSegmentsMember"}, "ConcentrationRiskByTypeAxis": None}
BENCHMARKS = {
    "SalesRevenueNetMember": "revenue", "RevenueFromContractWithCustomerMember": "revenue",
    "SalesRevenueGoodsNetMember": "revenue", "SalesRevenueProductLineMember": "revenue",
    "RevenueFromContractWithCustomerBenchmarkMember": "revenue", "RevenueBenchmarkMember": "revenue",
    "AccountsReceivableMember": "accounts receivable", "TradeAccountsReceivableMember": "accounts receivable",
}

_CONTEXT = re.compile(r"<xbrli:context\b[^>]*\bid=\"([^\"]+)\"[^>]*>(.*?)</xbrli:context>", re.DOTALL)
_MEMBER = re.compile(r"<xbrldi:explicitMember\b[^>]*\bdimension=\"([^\"]+)\"[^>]*>\s*([^<\s]+)\s*</xbrldi:explicitMember>")
_FACT = re.compile(r"<ix:nonFraction\b([^>]*)>(.*?)</ix:nonFraction>", re.DOTALL)
_ATTR = re.compile(r"([\w:-]+)=\"([^\"]*)\"")
_TAG = re.compile(r"<[^>]+>")


def _local(qname: str) -> str:
    return qname.split(":")[-1]


@dataclass
class Context:
    start: Optional[str]
    end: str                                    # the end of a period, or the instant
    dims: Dict[str, str] = field(default_factory=dict)      # axis (local name) → member (local name)
    qnames: Dict[str, str] = field(default_factory=dict)    # axis (local name) → member as tagged (prefix:name)

    @property
    def days(self) -> Optional[int]:
        if not self.start:
            return None
        return (date.fromisoformat(self.end) - date.fromisoformat(self.start)).days


@dataclass
class Fact:
    concept: str                                # local name: "Revenues"
    tag: str                                    # as tagged: "us-gaap:Revenues"
    value: float
    context: Context
    fact_id: str = ""


def parse_contexts(html: str) -> Dict[str, Context]:
    contexts: Dict[str, Context] = {}
    for context_id, body in _CONTEXT.findall(html):
        instant = re.search(r"<xbrli:instant>\s*([\d-]+)", body)
        start, end = re.search(r"<xbrli:startDate>\s*([\d-]+)", body), re.search(r"<xbrli:endDate>\s*([\d-]+)", body)
        if not instant and not (start and end):
            continue
        members = _MEMBER.findall(body)
        contexts[context_id] = Context(
            start=None if instant else start.group(1), end=instant.group(1) if instant else end.group(1),
            dims={_local(axis): _local(member) for axis, member in members},
            qnames={_local(axis): member for axis, member in members})
    return contexts


def _number(text: str, attrs: Dict[str, str]) -> Optional[float]:
    """The tagged number: its text, times ten to the power of `scale`, negated when `sign` says so."""
    fmt = attrs.get("format", "")
    if "zerodash" in fmt or "fixed-zero" in fmt:
        value = 0.0
    else:
        digits = _TAG.sub("", html_lib.unescape(text)).strip().replace(" ", "").replace(" ", "")
        if "numcommadecimal" in fmt or "num-comma-decimal" in fmt:
            digits = digits.replace(".", "").replace(",", ".")
        digits = re.sub(r"[,$()%]", "", digits)
        try:
            value = float(digits)
        except ValueError:
            return None
    value *= 10 ** int(attrs.get("scale") or 0)
    return -value if attrs.get("sign") == "-" else value


def parse_facts(html: str, concepts: Optional[Iterable[str]] = None) -> List[Fact]:
    """Every numeric fact of the given concepts (local names; all concepts when None)."""
    wanted = set(concepts) if concepts is not None else None
    contexts = parse_contexts(html)
    facts: List[Fact] = []
    for raw_attrs, text in _FACT.findall(html):
        attrs = dict(_ATTR.findall(raw_attrs))
        tag = attrs.get("name", "")
        if (wanted is not None and _local(tag) not in wanted) or attrs.get("contextRef") not in contexts:
            continue
        value = _number(text, attrs)
        if value is not None:
            facts.append(Fact(_local(tag), tag, value, contexts[attrs["contextRef"]], attrs.get("id", "")))
    return facts


def _only_axis(context: Context, axis: str) -> bool:
    """True when the fact is broken down by this axis alone (axes that only restate it do not count)."""
    if axis not in context.dims:
        return False
    for other, member in context.dims.items():
        if other == axis:
            continue
        allowed = _NEUTRAL_AXES.get(other, False)
        if allowed is False or (allowed is not None and member not in allowed):
            return False
    return True


def _is_year(context: Context) -> bool:
    return context.days is not None and 350 <= context.days <= 380


def breakdown(facts: List[Fact], axis: str) -> List[Dict[str, Any]]:
    """Annual revenue by member of one axis: [{member, member_qname, period_start, period_end, value, tag, fact_id}].

    A member's revenue can be tagged more than once (in the note and again in a summary table);
    the copies agree and one is kept. Where a company tags revenue under two concepts for the
    same member and year, the first of REVENUE_CONCEPTS wins.
    """
    rank = {c: i for i, c in enumerate(REVENUE_CONCEPTS)}
    best: Dict[Tuple[str, str], Fact] = {}
    for fact in facts:
        if fact.concept not in rank or not _is_year(fact.context) or not _only_axis(fact.context, axis):
            continue
        key = (fact.context.dims[axis], fact.context.end)
        if key not in best or rank[fact.concept] < rank[best[key].concept]:
            best[key] = fact
    return [{"member": member, "member_qname": f.context.qnames[axis], "period_start": f.context.start,
             "period_end": end, "value": f.value, "tag": f.tag, "fact_id": f.fact_id}
            for (member, end), f in sorted(best.items(), key=lambda kv: (kv[0][1], -kv[1].value), reverse=False)]


def customer_shares(facts: List[Fact]) -> List[Dict[str, Any]]:
    """Concentration percentages by customer: [{member, benchmark, period_start, period_end, percent, tag, fact_id}].

    The share is of revenue for a year, or of accounts receivable at a date; the benchmark says which.
    """
    shares: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for fact in facts:
        dims = fact.context.dims
        if fact.concept not in CONCENTRATION_CONCEPTS or CUSTOMER_AXIS not in dims:
            continue
        if any(axis not in (CUSTOMER_AXIS, BENCHMARK_AXIS, "ConcentrationRiskByTypeAxis") for axis in dims):
            continue                              # a share within one segment or region is not the company's
        if dims.get("ConcentrationRiskByTypeAxis", "CustomerConcentrationRiskMember") != "CustomerConcentrationRiskMember":
            continue
        benchmark = BENCHMARKS.get(dims.get(BENCHMARK_AXIS, ""), "")
        if not benchmark or (benchmark == "revenue" and not _is_year(fact.context)):
            continue
        key = (dims[CUSTOMER_AXIS], benchmark, fact.context.end)
        shares.setdefault(key, {
            "member": dims[CUSTOMER_AXIS], "member_qname": fact.context.qnames[CUSTOMER_AXIS], "benchmark": benchmark,
            "period_start": fact.context.start, "period_end": fact.context.end,
            "percent": round(fact.value * 100, 2), "tag": fact.tag, "fact_id": fact.fact_id})
    return sorted(shares.values(), key=lambda s: (s["period_end"], s["benchmark"], -s["percent"]))


# ── names ─────────────────────────────────────────────────────────────────────

def label_beside_figure(value: float, text: str) -> str:
    """The row label the filing prints in front of a figure: 'Time-based products $ 3,489,609' → 'Time-based products'.

    For a member tagged with a standard name the filing does not use (us-gaap:LicenseAndMaintenanceMember
    for Synopsys's "Time-based products"). Empty when the figure is not found as a table row.
    """
    for shown in (f"{value / 1e3:,.0f}", f"{value / 1e6:,.1f}", f"{value / 1e6:,.0f}"):
        for m in re.finditer(rf"(?<![\d,.]){re.escape(shown)}(?![\d,])", text):
            before = text[max(0, m.start() - 70):m.start()]
            label = re.search(r"([A-Z][A-Za-z&/,'’-]*(?:\s+[A-Za-z&/,'’-]+){0,5})\s*\$?\s*$", before)
            # a table row's label — not the words of a sentence that happens to end in the figure
            if label and not re.search(r"\b(?:total|ended|year|fiscal|net|of|generated|was|were|increased|decreased|"
                                       r"totaled|approximately|from|by|to|change|revenues?)\b", label.group(1), re.IGNORECASE):
                return " ".join(label.group(1).split())
    return ""


_GENERIC_TAIL = re.compile(r"(?:Segment|ReportableSegment|OperatingSegment|Member)+$")


def member_words(member: str) -> List[str]:
    """'ComputeAndNetworkingSegmentMember' → ['Compute', 'And', 'Networking']."""
    core = _GENERIC_TAIL.sub("", member) or member.replace("Member", "")
    return re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z]+|\d+|[a-z]+", core)


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def member_label(member: str, text: str, default: Optional[str] = None) -> str:
    """The member's name as the filing writes it ("Compute & Networking"), else its tag name spelt out.

    The tag is the name with spaces and punctuation removed — and "&" spelt "And"; the filing's
    own wording is the phrase that, squashed the same way, equals it. The most frequent such
    phrase wins. A tag that is an abbreviation ("ACG") takes the name the filing introduces it
    with: "Advanced Cellular Group (ACG)".
    """
    words = member_words(member)
    spelt = " ".join(words)
    targets = {_squash(spelt), _squash(" ".join(w for w in words if w.lower() != "and"))} - {""}
    if not targets:
        return member
    longest = max(len(t) for t in targets)
    counts: Dict[str, int] = {}
    for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(words[0][:3])}", text, re.IGNORECASE):
        window = text[m.start():m.start() + len(spelt) + 24]
        for end in range(1, len(window) + 1):
            squashed = _squash(window[:end])
            if len(squashed) > longest:
                break
            if squashed in targets and (end == len(window) or not window[end].isalnum()):
                phrase = " ".join(window[:end].split())
                if phrase.count("(") > phrase.count(")") and window[end:end + 1] == ")":
                    phrase += ")"
                counts[phrase] = counts.get(phrase, 0) + 1
                break
    if not counts and default is not None:
        return default                              # the filing never writes this name: the caller decides
    label = max(counts, key=lambda p: (p[:1].isupper(), counts[p], -len(p))) if counts else spelt
    if re.fullmatch(r"[A-Z]{2,6}", label):
        full = re.search(rf"((?:[A-Z][\w&-]*,?\s+(?:and\s+|&\s+|of\s+)?){{1,6}})\(\s*[\"“]?{label}[\"”]?\s*\)", text)
        if full:
            label = f"{' '.join(full.group(1).split())} ({label})"
    return label

"""
Business relationships from an annual report: segments, product lines, major customers,
suppliers and named competitors — each with the filing, section or XBRL tag, fiscal year and
period it comes from.

Two sources, by what each can be trusted with:

  inline XBRL   figures the company tagged itself (app/financials/ixbrl.py): revenue by segment
                and by product line, and each major customer's share of revenue or receivables.
                Read exactly; no model.
  filing text   names the figures do not carry: who the customers, suppliers and competitors
                are, and what the product lines are called (Item 1, Item 1A, and the segment
                and concentration notes). The local model is asked one narrow question per
                passage; nothing it returns is kept unless the passage itself names it, in a
                sentence about that kind of relationship. The sentence is stored as the quote.

A counterparty that is a company in the corpus is linked to that company; any other is kept as
an external organisation under the name the filing uses.
"""

from __future__ import annotations

import itertools
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.financials import ixbrl
from app.graph.entity_resolution import CompanyRef
from app.llm.provider import get_llm_provider
from app.utils.logging import get_logger

logger = get_logger(__name__)

CACHE_FILENAME = "relationships_cache.json"
CHUNK_CHAR_LIMIT = 7000
SEGMENT, PRODUCT, CUSTOMER, SUPPLIER, COMPETITOR = "segment", "product_line", "customer", "supplier", "competitor"
KINDS = (SEGMENT, PRODUCT, CUSTOMER, SUPPLIER, COMPETITOR)
TEXT_KINDS = (PRODUCT, CUSTOMER, SUPPLIER, COMPETITOR)
REL_TYPES = {SEGMENT: "HAS_SEGMENT", PRODUCT: "HAS_PRODUCT_LINE", CUSTOMER: "HAS_CUSTOMER",
             SUPPLIER: "HAS_SUPPLIER", COMPETITOR: "COMPETES_WITH"}
SECTIONS = ("Item 1", "Item 1A", "Item 8")           # business, risk factors, and the notes

_ZERO_WIDTH = re.compile("[​‌‍﻿]")


def clean_text(text: str) -> str:
    return " ".join(_ZERO_WIDTH.sub("", text).replace(" ", " ").split())


# ── organisations: one name per company, and whether it is in the corpus ───────

_SUFFIX = re.compile(
    r",?\s+(?:incorporated|inc|corporation|corp|company|co|limited|ltd|plc|llc|l\.l\.c|n\.v|nv|ag|s\.a|sa|"
    r"holdings?|group|technologies|technology)\.?$", re.IGNORECASE)
_LEGAL_ONLY = re.compile(r",?\s+(?:incorporated|inc|corporation|corp|co|limited|ltd|plc|llc|l\.l\.c|n\.v|nv|ag|s\.a|"
                         r"private|pvt|pte|gmbh|k\.k|s\.p\.a)\.?$", re.IGNORECASE)
_SHORT_FORM = re.compile(r",?\s+or\s+[A-Z][\w&-]*$|\s*\((?:the\s+)?[\"“][^)]*\)$")


def org_display(name: str) -> str:
    """The name without its legal form: 'Samsung Electronics Co., Ltd.' → 'Samsung Electronics'."""
    name = _SHORT_FORM.sub("", " ".join(name.replace("’", "'").split()))     # "…, Inc., or AMD" is AMD's full name
    name = re.sub(r"\s*\([^()]*\)?$", "", name) if re.search(r"\w\s*\([^()]*\)?$", name) else name   # "… (TSMC)", "… (d/b/a X"
    name = name.strip(" ,.;:()\"“”'")
    for _ in range(3):
        stripped = _LEGAL_ONLY.sub("", name).strip(" ,.")
        if stripped == name or not stripped:
            break
        name = stripped
    return name


def org_key(name: str) -> str:
    """What two spellings of one organisation share: lower case, no legal form, no punctuation."""
    name = org_display(name).lower()
    for _ in range(3):
        stripped = _SUFFIX.sub("", name).strip(" ,.")
        if stripped == name or not stripped:
            break
        name = stripped
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


class Organisations:
    """Resolves a name from a filing to a corpus company or to an external organisation."""

    def __init__(self, companies: Dict[str, CompanyRef], aliases: Optional[Dict[str, List[str]]] = None) -> None:
        self.companies = companies
        self._corpus: Dict[str, str] = {}                   # key → ticker
        self._exact: Dict[str, str] = {}                    # alias written exactly (tickers, "Lam") → ticker
        for ticker, ref in companies.items():
            for alias in [ref.name] + list(ref.aliases):
                if ref.match_flags(alias) == 0:
                    self._exact[alias] = ticker
                else:
                    self._corpus[org_key(alias)] = ticker
        self._external: Dict[str, str] = {}                 # key → canonical display name
        for canonical, others in (aliases or {}).items():
            for name in [canonical] + list(others):
                self._external[org_key(name)] = canonical

    def resolve(self, name: str) -> Dict[str, Any]:
        """{"name", "ticker" (None for an external organisation), "id"}."""
        shown = org_display(name)
        ticker = self._exact.get(shown) or self._corpus.get(org_key(shown))
        if ticker:
            return {"name": self.companies[ticker].name, "ticker": ticker, "id": self.companies[ticker].id}
        canonical = self._external.get(org_key(shown), shown)
        slug = re.sub(r"[^A-Z0-9]+", "-", org_key(canonical).upper()).strip("-")
        return {"name": canonical, "ticker": None, "id": f"ORG-{slug}"}


def defined_short_names(text: str) -> Dict[str, str]:
    """Short name → full name, for names the filing introduces: 'Taiwan Semiconductor … Limited, or TSMC'."""
    found: Dict[str, str] = {}
    name = (r"((?:[A-Z][\w&.'’-]*\s+){0,6}?[A-Z][\w&.'’-]*,?\s+"
            r"(?:Inc|Corp|Corporation|Company|Co|Ltd|Limited|LLC|plc|AG|N\.V)\.?,?(?:\s+Ltd\.?)?)")
    for pattern in (name + r",?\s+or\s+([A-Z][\w&-]{1,20})\b", name + r"\s*\(\s*(?:the\s+)?[\"“]([A-Z][\w& -]{1,20})[\"”]\s*\)",
                    name + r"\s*\(([A-Z][A-Z&-]{1,7})\)"):
        for m in re.finditer(pattern, text):
            found.setdefault(m.group(2).strip(), org_display(m.group(1)))
    return found


# ── inline XBRL: segments, product lines, customer shares ─────────────────────

_UNNAMED_CUSTOMER = re.compile(
    r"^(?:major|top|largest|undisclosed|significant|direct|end|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"customers?|distributors?|company|member|[a-j]|\d+|\s)+$", re.IGNORECASE)
_SEVERAL = re.compile(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|top)\b.*\b(?:customers|distributors)\b|"
                      r"\b(?:customers|distributors)\b", re.IGNORECASE)
_MARKET = re.compile(r"\b(?:products|markets|customers|distributors|manufacturers|services|applications)$", re.IGNORECASE)
_TOLERANCE = 0.005


def mark_aggregates(rows: List[Dict[str, Any]]) -> None:
    """Sets row["includes"] on a member whose figure is the sum of other members of the same year.

    A company tags totals on the same axis as their parts (NVIDIA's Data Center is Compute plus
    Networking). Read as separate lines they would be counted twice.
    """
    rows = [r for r in rows if r["value"] > 0]
    for row in sorted(rows, key=lambda r: -r["value"]):
        others = [r for r in rows if r is not row and r["value"] < row["value"] and not r.get("includes")]
        if not 2 <= len(others) <= 12:
            continue
        for size in range(2, min(len(others), 8) + 1):
            match = next((combo for combo in itertools.combinations(others, size)
                          if abs(sum(r["value"] for r in combo) - row["value"]) <= _TOLERANCE * row["value"]), None)
            if match:
                row["includes"] = [r["name"] for r in match]
                break


def structured_records(html: str, text: str, fiscal_years: Dict[str, int],
                       consolidated: Dict[str, float]) -> List[Dict[str, Any]]:
    """Segment, product-line and customer-share records from one filing's inline XBRL.

    fiscal_years: period end → fiscal year (as the company's own XBRL numbers its years);
    consolidated: period end → total revenue, to say whether the segments add up to it.
    """
    facts = ixbrl.parse_facts(html, set(ixbrl.REVENUE_CONCEPTS) | set(ixbrl.CONCENTRATION_CONCEPTS))
    records: List[Dict[str, Any]] = []

    def year_of(period_end: str) -> int:
        return fiscal_years.get(period_end) or int(period_end[:4])

    for kind, axis in ((SEGMENT, ixbrl.SEGMENT_AXIS), (PRODUCT, ixbrl.PRODUCT_AXIS)):
        rows = ixbrl.breakdown(facts, axis)
        labels = {m: ixbrl.member_label(m, text, default="") for m in {r["member"] for r in rows}}
        standard = {r["member"] for r in rows if r["member_qname"].split(":")[0] in ("us-gaap", "srt")}
        for member in [m for m, label in labels.items() if not label or m in standard]:
            # A standard tag carries the taxonomy's name, not the company's (us-gaap:LicenseMember for
            # Synopsys's "Upfront products"), and some names the filing never writes at all: take the
            # label printed beside the latest figure, if the figure is large enough to be found only
            # where it belongs
            latest = max((r for r in rows if r["member"] == member), key=lambda r: r["period_end"])
            beside = ixbrl.label_beside_figure(latest["value"], text) if latest["value"] >= 1e8 else ""
            labels[member] = beside or labels[member] or ixbrl.member_label(member, text)
        for period_end in sorted({r["period_end"] for r in rows}):
            year = [dict(r, name=labels[r["member"]]) for r in rows if r["period_end"] == period_end]
            mark_aggregates(year)
            total = consolidated.get(period_end)
            parts = [r for r in year if not r.get("includes")]
            # A lone member that is the whole company ("one reportable segment") is still a segment;
            # a total tagged beside its parts is not one more segment
            year = [r for r in year if not (r.get("includes") and total and len(year) > 1
                                            and abs(r["value"] - total) <= _TOLERANCE * total)]
            parts_sum = sum(r["value"] for r in parts)
            for r in year:
                name = r["name"]
                if kind == SEGMENT and len(year) == 1 and re.fullmatch(r"(?:single\s+|one\s+)?reportable segment", name, re.IGNORECASE):
                    name = "single reportable segment"
                record = {
                    "kind": kind, "name": name, "value": r["value"], "unit": "USD",
                    "fiscal_year": year_of(period_end), "period_start": r["period_start"], "period_end": period_end,
                    "source": "inline XBRL", "xbrl_tag": r["tag"], "xbrl_axis": axis, "xbrl_member": r["member_qname"],
                    "xbrl_fact_id": r["fact_id"],
                }
                if r.get("includes"):
                    record["includes"] = r["includes"]
                if total:
                    record["share_of_revenue_pct"] = round(100 * r["value"] / total, 1)
                    if kind == SEGMENT:
                        record["segments_sum_to_revenue"] = abs(parts_sum - total) <= 0.01 * total
                records.append(record)

    for share in ixbrl.customer_shares(facts):
        label = ixbrl.member_label(share["member"], text)
        # "HPInc" and "Customerthree" are the tag's spelling, not a name
        label = re.sub(r"([A-Z]{2,})([A-Z][a-z])", r"\1 \2", label)
        label = re.sub(r"\b(Customer|Distributor)(one|two|three|four|five|six)\b", lambda m: f"{m.group(1)} {m.group(2).title()}", label)
        words = " ".join(ixbrl.member_words(share["member"]))
        group = bool(_SEVERAL.search(words) or _MARKET.search(words))
        named = not _UNNAMED_CUSTOMER.match(words) and not group
        records.append({
            "kind": CUSTOMER, "name": label if named else f"{label} (not named in the filing)",
            "named": named, "group": group,
            "percent": share["percent"], "of": share["benchmark"],
            "fiscal_year": year_of(share["period_end"]), "period_start": share["period_start"],
            "period_end": share["period_end"], "source": "inline XBRL", "xbrl_tag": share["tag"],
            "xbrl_axis": ixbrl.CUSTOMER_AXIS, "xbrl_member": share["member_qname"], "xbrl_fact_id": share["fact_id"],
        })
    return records


# ── filing text: which passages, and the narrow questions ─────────────────────

_CUES: Dict[str, Tuple[Tuple[str, int], ...]] = {
    COMPETITOR: ((r"competitors? (?:include|are|consist|such as)|compet(?:e|es|ing) (?:with|against)|"
                  r"competition (?:from|includes)|principal competitors|primary competitors", 6),
                 (r"\bcompetitors?\b", 1), (r"\bcompetition\b", 1)),
    SUPPLIER: ((r"\bfoundr(?:y|ies)\b", 2), (r"third[- ]party (?:foundr|manufactur|contract|assembl|supplier)", 3),
               (r"\bsuppliers?\b", 1), (r"\bsubcontractors?\b|contract manufacturers?|\bOSATs?\b", 2),
               (r"sole[- ]source|single[- ]source|limited number of suppliers", 2),
               (r"(?:rely|depend|relies|depends) on[^.]{0,80}(?:manufactur|suppl|foundr|fabricat)", 4)),
    CUSTOMER: ((r"(?:customers?|distributors?)[^.]{0,160}\d{1,2}(?:\.\d)?\s?%|\d{1,2}(?:\.\d)?\s?%[^.]{0,160}"
                r"(?:customers?|distributors?|net revenue|total revenue|net sales)", 5),
               (r"largest customers?|major customers?|significant customers?|10% or more|more than 10%|ten percent", 3),
               (r"\bcustomers (?:include|are|such as)\b|\bcustomers?,? including\b|end customers?", 3)),
    PRODUCT: ((r"\bproducts? (?:include|consist|portfolio|lines?|families|offerings?)\b|our products\b", 3),
              (r"\bproducts?\b", 1), (r"\bplatforms?\b|\bsolutions\b", 1)),
}
_PASSAGES = {COMPETITOR: 4, SUPPLIER: 4, CUSTOMER: 6, PRODUCT: 3}
MAX_PRODUCT_LINES = 12
_MIN_SCORE = {COMPETITOR: 6, SUPPLIER: 3, CUSTOMER: 3, PRODUCT: 6}
_GROUPS = {COMPETITOR: ("Item 1", "Item 1A"), SUPPLIER: ("Item 1", "Item 1A"),
           CUSTOMER: ("Item 1", "Item 1A", "Item 8"), PRODUCT: ("Item 1",)}


def passage_score(text: str, kind: str) -> int:
    return sum(min(len(re.findall(pattern, text, re.IGNORECASE)), 6) * weight for pattern, weight in _CUES[kind])


def select_passages(chunks: List[Dict[str, Any]], kind: str) -> List[Dict[str, Any]]:
    """The parent chunks of the right sections most likely to state this kind of relationship, best first."""
    scored = []
    for i, chunk in enumerate(chunks):
        if not chunk.get("is_parent") or chunk.get("section_group") not in _GROUPS[kind]:
            continue
        score = passage_score(chunk.get("text", ""), kind)
        if score >= _MIN_SCORE[kind]:
            # the business description states relationships; a risk factor mostly warns about them
            scored.append((-(score + (3 if chunk.get("section_group") == "Item 1" else 0)), i, chunk))
    return [chunk for _, _, chunk in sorted(scored, key=lambda t: t[:2])[:_PASSAGES[kind]]]


class _Org(BaseModel):
    name: str
    detail: str = ""


class _Orgs(BaseModel):
    items: List[_Org] = Field(default_factory=list)


class _Customer(BaseModel):
    name: str
    percent: Optional[float] = None
    of: str = ""
    fiscal_year: Optional[int] = None


class _Customers(BaseModel):
    items: List[_Customer] = Field(default_factory=list)


class _Products(BaseModel):
    items: List[str] = Field(default_factory=list)


_SYSTEM = ("You extract business facts from SEC annual reports. Report only what the text states. "
           "Respond with valid JSON only.")
_ASK = {
    COMPETITOR: (
        "List every company this text names as a competitor of {company}.\n"
        "Only companies named by name as competing with {company} or its products. For each, give the area "
        "of competition if the text states it (a few words), else an empty string.\n"
        "Do not list: customers, suppliers, partners, categories of companies without a name, or {company} itself.\n"
        "If the text names no competitor, return an empty list.\n\n"
        'Return JSON: {{"items": [{{"name": "<company name as written>", "detail": "<area, or empty>"}}]}}'),
    SUPPLIER: (
        "List every company this text names as a supplier to {company}: foundries that make its wafers, "
        "assembly, test or packaging subcontractors, contract manufacturers, and suppliers of materials, "
        "equipment or components.\n"
        "For each, say what it supplies in a few words as the text states it (for example \"wafer foundry\", "
        "\"assembly and test\", \"memory\").\n"
        "Do not list: customers, competitors, categories of suppliers without a name, or {company} itself.\n"
        "If the text names no supplier, return an empty list.\n\n"
        'Return JSON: {{"items": [{{"name": "<company name as written>", "detail": "<what it supplies>"}}]}}'),
    CUSTOMER: (
        "List every customer of {company} that this text identifies, by name or by the label the text uses "
        "(for example \"Customer A\").\n"
        "For each, give the percentage the text states and what it is a percentage of (\"revenue\" or "
        "\"accounts receivable\"), and the fiscal year the percentage is for. If the text gives several years, "
        "use the latest. If it states no percentage, leave percent null.\n"
        "Do not list: suppliers, competitors, or kinds of customers without a name or label.\n"
        "If the text identifies no customer, return an empty list.\n\n"
        'Return JSON: {{"items": [{{"name": "<customer as written>", "percent": <number or null>, '
        '"of": "<revenue | accounts receivable | empty>", "fiscal_year": <year or null>}}]}}'),
    PRODUCT: (
        "List the main product lines of {company} as this text names them: its product families, brands or "
        "product categories (each 1 to 6 words, as written in the text).\n"
        "Do not list: end markets, customers, technologies it only uses, or whole sentences. At most 12.\n"
        "If the text names no product line, return an empty list.\n\n"
        'Return JSON: {{"items": ["<product line as written>"]}}'),
}
_MODELS = {COMPETITOR: _Orgs, SUPPLIER: _Orgs, CUSTOMER: _Customers, PRODUCT: _Products}


def build_prompt(company: str, kind: str, text: str) -> str:
    return (f"Company: {company}\nDocument: annual report (Form 10-K)\n\nText:\n---\n"
            f"{clean_text(text)[:CHUNK_CHAR_LIMIT]}\n---\n\n" + _ASK[kind].format(company=company))


# ── grounding: the passage must say it, in a sentence about that relationship ──

_CONTEXT = {
    COMPETITOR: re.compile(r"compet|rival", re.IGNORECASE),
    SUPPLIER: re.compile(r"foundr|suppl|manufactur|subcontract|assembl|fabricat|outsourc|purchas|sourc|"
                         r"packag|\btest|vendor|procure", re.IGNORECASE),
    CUSTOMER: re.compile(r"customer|distributor|accounted for|% of|percent of|sales to|sold to|revenue", re.IGNORECASE),
}
_REACH = 320                    # how far around a customer's name its percentage may be printed
_LIST_REACH = 1200              # how far back a bulleted list's introduction may be
_GENERIC = re.compile(
    r"^(?:the\s+)?(?:company|companies|customers?|competitors?|suppliers?|vendors?|distributors?|oems?|odms?|"
    r"foundr(?:y|ies)|manufacturers?|subcontractors?|others?|third part(?:y|ies)|cloud service providers?|"
    r"hyperscalers?|governments?|various|many|several|large|other)(?:\s+\w+){0,2}$", re.IGNORECASE)


# "Taiwan-headquartered customers", "AI model makers", "CSPs": kinds of customer, not customers
_KIND_OF_CUSTOMER = re.compile(r"(?:\b[a-z][a-z-]+|^[A-Z]{2,6}s)$|\b[Cc]ustomers?\b|\b[Dd]istributors?\b")
_CUSTOMER_LABEL = re.compile(r"(?:(?:Direct|Indirect|End)\s+)?(?:Customer|Distributor)\s+(?:[A-Z]|\d{1,2})")


def _find(name: str, text: str) -> List[re.Match]:
    pattern = r"(?<![\w-])" + r"[\s,.]*".join(re.escape(part) for part in re.split(r"[\s,.]+", name) if part) + r"(?![\w-])"
    return list(re.finditer(pattern, text, re.IGNORECASE))


_NOT_A_STOP = re.compile(r"\b(Inc|Corp|Co|Ltd|Mr|Ms|Dr|No|U\.S|e\.g|i\.e)\.")


def _sentence(text: str, start: int, end: int, limit: int = 420, bullets: bool = True,
              with_previous: bool = False) -> str:
    """The sentence around a span — for the record's quote, and to see what the sentence is about.

    With bullets=False a bulleted list counts as one sentence with the line that introduces it
    ("Our current competitors include: • … such as AMD; • …"). with_previous adds the sentence before.
    """
    masked = _NOT_A_STOP.sub(lambda m: m.group(0)[:-1] + "\u0001", text)
    left = max(masked.rfind(". ", 0, start), masked.rfind("• ", 0, start) if bullets else -1)
    if with_previous and left > 0:
        # "We compete with many companies. Examples include A, B and C.": the names' sentence leans on the one before
        left = masked.rfind(". ", 0, left)
    left = left + 2 if left >= max(0, start - limit) else max(0, start - limit)
    right = masked.find(". ", end)
    right = min(right + 1 if right != -1 else len(text), end + limit)
    return text[left:right].strip()


def ground(kind: str, items: List[Dict[str, Any]], text: str, own_names: Iterable[str]) -> List[Dict[str, Any]]:
    """The items the passage itself supports, each with the sentence it rests on.

    Kept only if the name is written in the passage, is a name rather than a kind of company,
    is not the filer itself, and — for customers, suppliers and competitors — stands in
    a sentence about that relationship. A percentage is kept only if the passage prints it nearby.
    """
    text = clean_text(text)
    own = {org_key(n) for n in own_names}
    kept: List[Dict[str, Any]] = []
    seen: set = set()
    for item in items:
        name = " ".join(str(item.get("name") or "").split()).strip(" ,.;:")
        label = kind == CUSTOMER and bool(_CUSTOMER_LABEL.fullmatch(name))       # "Customer A": the filing's own label
        if kind != PRODUCT and re.search(r",\s+(?!Inc|Ltd|LLC|Co\b|Corp|Limited|S\.A|N\.V|or\b)", name):
            continue                                                             # "Amazon, Apple": two names in one
        if len(name) < 2 or len(name) > 80 or org_key(name) in own or not org_key(name) or (
                _GENERIC.match(name) and not label):
            continue
        if kind != PRODUCT and not re.search(r"[A-Z]", name):
            continue
        if kind == CUSTOMER and _KIND_OF_CUSTOMER.search(name) and not _CUSTOMER_LABEL.fullmatch(name):
            continue
        mentions = _find(name, text)
        if not mentions:
            continue
        context = _CONTEXT.get(kind)
        if context is not None:
            # the sentence that names it — or the one it follows on from — must be about that
            # relationship; a sentence merely nearby is not enough
            mentions = [m for m in mentions if context.search(
                _sentence(text, m.start(), m.end(), limit=_LIST_REACH, bullets=False, with_previous=True))]
            if not mentions:
                continue
        key = org_key(name)
        if key in seen:
            continue
        seen.add(key)
        mention = mentions[0]
        record: Dict[str, Any] = {"name": text[mention.start():mention.end()]}
        if kind == CUSTOMER:
            percent = item.get("percent")
            if percent is not None:
                shown = f"{float(percent):g}"
                near = [m for m in mentions
                        if re.search(rf"(?<![\d.]){re.escape(shown)}\s?(?:%|percent)(?!\s+or\s+(?:more|greater))",
                                     text[max(0, m.start() - _REACH):m.end() + _REACH])]
                if near:
                    mention = near[0]
                    record.update(percent=float(percent), of=_benchmark(str(item.get("of") or ""), text, mention))
                    if item.get("fiscal_year"):
                        record["stated_year"] = int(item["fiscal_year"])
        elif item.get("detail"):
            detail = " ".join(str(item["detail"]).split())
            record["detail"] = detail if len(detail) <= 80 else detail[:80].rsplit(" ", 1)[0] + "…"
        record["quote"] = _sentence(text, mention.start(), mention.end())
        kept.append(record)
    return kept


def _benchmark(stated: str, text: str, mention: re.Match) -> str:
    window = text[max(0, mention.start() - _REACH):mention.end() + _REACH].lower()
    if "receivable" in stated.lower() and "receivable" in window:
        return "accounts receivable"
    if re.search(r"revenue|net sales|sales", window):
        return "revenue"
    return "accounts receivable" if "receivable" in window else ""


# ── per-filing extraction (cached) ────────────────────────────────────────────

def _load_cache(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


async def extract_text_records(
    chunks_dir: Path,
    company: CompanyRef,
    force: bool = False,
    llm: Any = None,
    progress: Optional[Callable[[str], None]] = None,
) -> List[Dict[str, Any]]:
    """Customer, supplier, competitor and product-line records from one annual report's text.

    The model's raw answers are cached per passage and kind (relationships_cache.json next to
    chunks.json); grounding is applied on the way out, so improving it needs no new model calls.
    """
    chunks = json.loads((chunks_dir / "chunks.json").read_text(encoding="utf-8"))
    cache_path = chunks_dir / CACHE_FILENAME
    cache = {} if force else _load_cache(cache_path)
    llm = llm or get_llm_provider()
    own_names = [company.name] + list(company.aliases)
    records: List[Dict[str, Any]] = []
    for kind in TEXT_KINDS:
        cache.setdefault(kind, {})
        for chunk in select_passages(chunks, kind):
            cid = chunk["chunk_id"]
            if cid not in cache[kind]:
                try:
                    out = await llm.generate_structured(
                        prompt=build_prompt(company.name, kind, chunk["text"]), output_model=_MODELS[kind],
                        system_prompt=_SYSTEM, temperature=0.0, max_tokens=900)
                except Exception as e:  # noqa: BLE001 — not cached, so a rerun retries the passage
                    logger.warning("relationship_chunk_failed", kind=kind, chunk_id=cid, error=str(e)[:200])
                    continue
                cache[kind][cid] = [i if isinstance(i, str) else i.model_dump() for i in out.items]
                cache_path.write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")
                if progress:
                    progress(f"{kind} {cid}")
            raw = [{"name": i} if isinstance(i, str) else i for i in cache[kind][cid]]
            for found in ground(kind, raw, chunk["text"], own_names):
                records.append({"kind": kind, **found, "source": "filing text", "section": chunk.get("section") or "",
                                "source_chunk_id": cid})
    business = clean_text(" ".join(c["text"] for c in chunks if c.get("is_parent") and c.get("section_group") == "Item 1"))
    return _main_product_lines(records, business)


def _main_product_lines(records: List[Dict[str, Any]], business: str) -> List[Dict[str, Any]]:
    """Keeps the product lines the business description names most often (at most MAX_PRODUCT_LINES).

    Asked for product lines, the model also returns applications and one-off part names; the
    lines a company is built around are the ones Item 1 keeps coming back to.
    """
    products: Dict[str, Dict[str, Any]] = {}
    for r in (r for r in records if r["kind"] == PRODUCT):
        products.setdefault(re.sub(r"[^a-z0-9]+", " ", r["name"].lower()).strip(), r)
    ranked = sorted(products.values(), key=lambda r: -len(_find(r["name"], business)))
    keep = {id(r) for r in ranked[:MAX_PRODUCT_LINES] if len(_find(r["name"], business)) >= 2}
    return [r for r in records if r["kind"] != PRODUCT or id(r) in keep]


def merge_filing_records(structured: List[Dict[str, Any]], text_records: List[Dict[str, Any]],
                         organisations: Organisations, short_names: Dict[str, str],
                         fiscal_year: int, period_start: Optional[str], period_end: str) -> List[Dict[str, Any]]:
    """One filing's records: text records dated with the filing's fiscal year, counterparties resolved,
    repeats folded together, and a named customer from the text joined to its tagged share.
    """
    out: List[Dict[str, Any]] = [dict(r) for r in structured]
    tagged_customers = [r for r in out if r["kind"] == CUSTOMER]
    by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for record in text_records:
        record = dict(record, fiscal_year=fiscal_year, period_start=period_start, period_end=period_end)
        kind = record["kind"]
        if kind == PRODUCT:
            key = (kind, re.sub(r"[^a-z0-9]+", " ", record["name"].lower()).strip())
            if any(r["kind"] == PRODUCT and re.sub(r"[^a-z0-9]+", " ", r["name"].lower()).strip() == key[1] for r in structured):
                continue                                    # already there with its revenue
        else:
            if kind == CUSTOMER and _CUSTOMER_LABEL.fullmatch(record["name"]):
                record.update(label=record["name"], name=f"{record['name']} (not named in the filing)", named=False)
                key = (kind, record["name"])
            else:
                target = organisations.resolve(short_names.get(record["name"], record["name"]))
                record.update(name=target["name"], target_id=target["id"], target_ticker=target["ticker"])
                key = (kind, target["id"])
        known = by_key.get(key)
        if known is None:
            by_key[key] = record
            out.append(record)
        elif kind == CUSTOMER and record.get("percent") is not None and known.get("percent") is None:
            known.update({k: record[k] for k in ("percent", "of", "quote", "section", "source_chunk_id", "stated_year")
                          if k in record})
        elif record.get("detail") and not known.get("detail"):
            known["detail"] = record["detail"]

    # A named customer in the text whose share the company also tagged: one fact, with both sources
    latest = [r for r in tagged_customers if r["period_end"] == period_end]
    for record in [r for r in out if r["kind"] == CUSTOMER and r["source"] == "filing text" and r.get("percent") is not None]:
        twin = next((t for t in latest if t["of"] == record.get("of") and abs(t["percent"] - record["percent"]) < 0.51
                     and not t.get("merged") and not t.get("confirmed_by_text")), None)
        if twin is None:
            continue
        if _CUSTOMER_LABEL.fullmatch(record.get("label") or ""):
            # the text's "Customer A" and the tagged share are the same fact: the tagged one stays —
            # it may carry the name (Intel tags Dell, Lenovo and HP), and it has the exact figure
            record["merged"] = True
            twin.update(confirmed_by_text=True, quote=record.get("quote"), section=record.get("section"),
                        source_chunk_id=record.get("source_chunk_id"))
        else:
            record.update(xbrl_tag=twin["xbrl_tag"], xbrl_member=twin["xbrl_member"], confirmed_by_xbrl=True)
            twin["merged"] = True
    # Where the company itself tags its revenue by product line, those are its product lines; names
    # picked out of the text are only used where it does not (or tags just "Product" and "Service")
    tagged_lines = {r["name"] for r in structured if r["kind"] == PRODUCT and not _REVENUE_TYPE.match(r["name"])}
    if len(tagged_lines) >= 3:
        out = [r for r in out if not (r["kind"] == PRODUCT and r["source"] == "filing text")]
    products_named_as_segments = {re.sub(r"[^a-z0-9]+", " ", r["name"].lower()).strip() for r in out if r["kind"] == SEGMENT}
    out = [r for r in out if not (r["kind"] == PRODUCT and r["source"] == "filing text"
                                  and re.sub(r"[^a-z0-9]+", " ", r["name"].lower()).strip() in products_named_as_segments)]
    for record in tagged_customers:
        if record.get("named") and not record.get("merged"):
            target = organisations.resolve(short_names.get(record["name"], record["name"]))
            record.update(name=target["name"], target_id=target["id"], target_ticker=target["ticker"])
    return [r for r in out if not r.get("merged")]


_REVENUE_TYPE = re.compile(
    r"(?:products?|services?|licen[cs]es?|maintenance|subscriptions?|systems?|technology|customer support|other|"
    r"and|related|revenue|sales|\W)+$", re.IGNORECASE)


def coverage(records: List[Dict[str, Any]]) -> Dict[str, Counter]:
    """ticker → how many records of each kind."""
    counts: Dict[str, Counter] = {}
    for r in records:
        counts.setdefault(r["ticker"], Counter())[r["kind"]] += 1
    return counts

"""
Claim validator — checks that each claim is supported by the text it cites.

Citation resolution (synthesis.py) only proves a claim's evidence IDs exist.
This gate checks the claim against the cited evidence text itself, so a
figure or clause the model added from elsewhere is flagged instead of shown
as verified. Deterministic (no LLM call): fast, repeatable, testable.

A claim is unsupported when any of these hold:
  1. Numbers — a figure in the claim (money, percent, count, year) does not
     appear in the cited text, allowing for $ / commas / million-billion scaling.
  2. Invented clause — 3+ consecutive content words of the claim are absent
     from the cited text.
  3. Low overlap — fewer than half of the claim's content words appear.

Unsupported claims are kept but marked verified=False with a reason, so the
UI shows them as unverified rather than hiding them.
"""

from __future__ import annotations

import re
from typing import Iterable, List, Mapping, Optional, Protocol, Set

from app.models.provenance import Claim

MIN_OVERLAP = 0.5
MAX_MISSING_RUN = 3
# Relative tolerance for numbers the model rounded (e.g. 4,737 million → $4.7 billion)
NUMBER_TOLERANCE = 0.015

_STOPWORDS = set(
    """the a an and or of to in on for with by from as at is are was were be been being this that these
    those its it their our we us which who whom whose what when where how why not no any all some such other
    than then also into over under about including include includes could would should may might can will has
    have had do does did per each both more most less many much very only well while within without across
    among between through during before after upon against""".split()
)
# Reporting verbs and filler the model wraps facts in — not facts themselves
_FILLER = set(
    """describe describes described mention mentions mentioned note notes noted state states stated say says
    said disclose discloses disclosed report reports reported indicate indicates indicated highlight
    highlights highlighted face faces faced related relating potential significant various certain specific
    company company's companies""".split()
)

_SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}

# A number not glued to letters/hyphens (skips "10-K", "DEF-14A", "Item 1A"), with an optional scale word
_NUMBER_RE = re.compile(
    r"(?<![\w-])\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?![\w-]*[A-Za-z])\s*(%|percent|thousand|million|billion|trillion)?",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[a-z][a-z'-]+")


class EvidenceLike(Protocol):
    text: str
    document_id: str
    section: str


def _content_words(text: str, exempt: Set[str]) -> List[str]:
    words = []
    for w in _WORD_RE.findall(text.lower()):
        w = w.removesuffix("'s").removesuffix("’s").strip("'-")
        if len(w) > 3 and w not in _STOPWORDS and w not in _FILLER and w not in exempt:
            words.append(w)
    return words


def _stem(word: str) -> str:
    """Crude stem: a 5-character prefix matches impact/impacted, control/controls."""
    return word[:5]


def _number_values(text: str) -> List[float]:
    """Every number in the text as a set of plausible values (raw and scaled)."""
    values: List[float] = []
    for m in _NUMBER_RE.finditer(text):
        whole, frac, unit = m.group(1), m.group(2), (m.group(3) or "").lower()
        value = float(whole.replace(",", "") + (f".{frac}" if frac else ""))
        values.append(value)
        if unit in _SCALES:
            values.append(value * _SCALES[unit])
        else:
            # Financial statements are "in millions": a bare 4,737 may mean $4,737 million
            values.append(value * 1e6)
    return values


_MONTH_BEFORE_RE = re.compile(
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s*$", re.IGNORECASE
)


def _claim_numbers(text: str) -> List[tuple[str, float]]:
    """Numbers in a claim with their display form, scaled when a unit follows.

    Day-of-month numbers ("January 26") are skipped; the year that follows is still checked.
    """
    out = []
    for m in _NUMBER_RE.finditer(text):
        if _MONTH_BEFORE_RE.search(text[max(0, m.start() - 12):m.start()]):
            continue
        whole, frac, unit = m.group(1), m.group(2), (m.group(3) or "").lower()
        value = float(whole.replace(",", "") + (f".{frac}" if frac else ""))
        if unit in _SCALES:
            value *= _SCALES[unit]
        out.append((m.group(0).strip(), value))
    return out


def _number_supported(value: float, evidence_values: Iterable[float]) -> bool:
    for ev in evidence_values:
        if ev == value:
            return True
        if value and ev and abs(ev - value) / max(abs(ev), abs(value)) <= NUMBER_TOLERANCE:
            return True
    return False


def unsupported_numbers(text: str, support: str) -> List[str]:
    """Figures and years in `text` that `support` does not contain (same tolerance as claim checks)."""
    values = _number_values(support)
    return [shown for shown, value in _claim_numbers(text) if not _number_supported(value, values)]


def check_claim(claim_text: str, evidence_texts: List[str], exempt_words: Optional[Set[str]] = None) -> List[str]:
    """Reasons the claim is not supported by the evidence (empty list = supported)."""
    haystack = "\n".join(evidence_texts)
    if not haystack.strip():
        return ["The cited evidence has no text to check against."]

    exempt = {w.lower() for w in (exempt_words or set())}
    reasons: List[str] = []

    # 1. Numbers
    evidence_values = _number_values(haystack)
    for shown, value in _claim_numbers(claim_text):
        if not _number_supported(value, evidence_values):
            reasons.append(f"The figure “{shown}” does not appear in the cited evidence.")

    # 2 & 3. Content words
    words = _content_words(claim_text, exempt)
    if words:
        evidence_stems = {_stem(w) for w in _content_words(haystack, set())}
        missing_flags = [_stem(w) not in evidence_stems for w in words]
        run = longest = 0
        for missing in missing_flags:
            run = run + 1 if missing else 0
            longest = max(longest, run)
        missing_words = [w for w, m in zip(words, missing_flags) if m]
        overlap = 1 - len(missing_words) / len(words)
        if longest >= MAX_MISSING_RUN:
            reasons.append(
                "Part of the claim is not in the cited evidence: " + ", ".join(missing_words[:6]) + "."
            )
        elif overlap < MIN_OVERLAP:
            reasons.append(
                f"Only {overlap:.0%} of the claim's key terms appear in the cited evidence."
            )
    return reasons


def exempt_terms(question: str, items: Iterable[EvidenceLike]) -> Set[str]:
    """Words a claim may use without the evidence containing them.

    Filings refer to themselves as "we", so the subject company's name and
    ticker (from the question and the cited document IDs) are exempt.
    """
    exempt: Set[str] = set()
    for word in re.findall(r"[A-Za-z][\w.-]*", question):
        if word[:1].isupper():
            exempt.add(word.lower().removesuffix("'s"))
    for item in items:
        # DOC-NVDA-10-K-2026 → nvda
        parts = (item.document_id or "").split("-")
        if len(parts) > 1:
            exempt.add(parts[1].lower())
    exempt.update(_COMPANY_ALIASES.get(t, "") for t in list(exempt))
    exempt.discard("")
    return exempt


# Ticker → the name filings and claims use for the company
_COMPANY_ALIASES = {
    "nvda": "nvidia",
    "amd": "amd",
    "intc": "intel",
    "avgo": "broadcom",
    "amat": "applied",
    "qcom": "qualcomm",
    "tsm": "tsmc",
    "mu": "micron",
    "txn": "texas",
    "asml": "asml",
    "lrcx": "lam",
    "klac": "kla",
}


def _asked_tickers(question: str) -> List[str]:
    from app.tools.leadership_query import companies_in
    return companies_in(question)


def _filing_ticker(document_id: str) -> str:
    parts = (document_id or "").split("-")
    return parts[1] if len(parts) > 2 and parts[0] == "DOC" else ""


def _foreign_filings(question: str, cited: List[EvidenceLike]) -> List[str]:
    """Filings a claim cites that belong to companies the question doesn't ask about."""
    asked = set(_asked_tickers(question))
    if not asked or not cited:
        return []
    return sorted({
        it.document_id for it in cited
        if _filing_ticker(it.document_id) and _filing_ticker(it.document_id) not in asked
    })


def validate_claims(
    claims: List[Claim],
    evidence_by_id: Mapping[str, EvidenceLike],
    question: str,
    sub_question: str = "",
) -> List[Claim]:
    """Mark each claim verified or not against its cited evidence text.

    A claim that fails keeps its citations but gets verified=False and the
    reasons in validation_notes. Words from the sub-question are the claim's
    framing ("Intel faces supply chain risks including …"), not facts, so
    they are exempt from the word checks — the facts after them still count.
    """
    topic_words = set(_content_words(sub_question, set()))
    validated: List[Claim] = []
    for claim in claims:
        cited = [evidence_by_id[eid] for eid in claim.evidence_ids if eid in evidence_by_id]
        # Graph rows and chart captions are structured data, not prose: only numbers are checked
        texts = [f"{it.text}\n{it.document_id} {it.section}" for it in cited]
        exempt = exempt_terms(question, cited) | topic_words
        reasons = check_claim(claim.claim, texts, exempt)
        if any(getattr(it, "tool", "vector") != "vector" for it in cited):
            reasons = [r for r in reasons if r.startswith("The figure")]
        foreign = _foreign_filings(question, cited)
        if foreign:
            reasons.append(f"Cites another company's filing ({', '.join(foreign)}) for a question about "
                           f"{', '.join(_asked_tickers(question))}.")
        if reasons:
            validated.append(claim.model_copy(update={"verified": False, "validation_notes": reasons}))
        else:
            validated.append(claim)
    return validated

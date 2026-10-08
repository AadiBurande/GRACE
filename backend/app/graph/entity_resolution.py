"""
Entity resolution for leadership facts.

People: the same person appears as "Mr. Huang", "Jen-Hsun Huang",
"Jen-Hsun (Jensen) Huang" or "Lip-Bu Tan". A normalised key (honorifics,
suffixes and middle initials removed, case-folded) plus a small alias map
gives one Person node per human.

Companies: leadership edges attach to one canonical Company node per ticker
(COMPANY-NVDA, …) built from the filing manifest, instead of whatever
spelling the extractor produced ("NVIDIA", "NVIDIA Corporation", "Nvidia Corp").
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

_HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "prof", "sir", "dame"}
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "cpa", "esq"}

# Genuine variants of the same person that normalisation can't unify
# (nickname vs. legal name). Keys and values are person keys.
PERSON_ALIASES: Dict[str, str] = {
    "jensen huang": "jen-hsun huang",
    "jen hsun huang": "jen-hsun huang",
    "lisa su": "lisa t su",
}


# Common first-name nicknames → formal form ("Pat Gelsinger" = "Patrick Gelsinger")
FIRST_NAME_FORMS: Dict[str, str] = {
    "pat": "patrick", "rob": "robert", "bob": "robert", "jim": "james", "bill": "william",
    "mike": "michael", "dave": "david", "tom": "thomas", "chris": "christopher", "matt": "matthew",
    "dan": "daniel", "ben": "benjamin", "tony": "anthony", "ed": "edward", "rick": "richard",
    "dick": "richard", "joe": "joseph", "ken": "kenneth", "greg": "gregory", "jeff": "jeffrey",
    "steve": "stephen", "sam": "samuel", "kate": "katherine", "liz": "elizabeth", "sue": "susan",
    "abhi": "abhijit",
}


def clean_person_name(name: str) -> str:
    """Display form: drop honorifics, suffixes and parenthesised nicknames; tidy spacing."""
    name = re.sub(r"\([^)]*\)", " ", name or "")          # "Jen-Hsun (Jensen) Huang"
    name = re.sub(r"[‘’]", "'", name)
    tokens = [t for t in re.split(r"[\s,]+", name.strip()) if t]
    # Compare without dots so "Ph.D." and "M.D." match "phd" / "md"
    kept = [t for t in tokens if t.lower().replace(".", "") not in _HONORIFICS | _SUFFIXES]
    # A stray leading letter from table layout ("M Timothy M. Archer"); a real initial has a dot
    if len(kept) > 2 and len(kept[0]) == 1 and kept[0].isalpha():
        kept = kept[1:]
    display = " ".join(kept)
    # Proxies print director names in capitals ("DAWN HUDSON"): show them in title case
    if display.isupper():
        display = re.sub(r"[A-Za-z]+", lambda m: m.group(0).capitalize(), display.lower())
    return display


def person_key(name: str) -> str:
    """Matching key: lower-case, no punctuation except hyphens, no middle initials."""
    display = clean_person_name(name).lower()
    tokens = [re.sub(r"[^a-z\-']", "", t) for t in display.split()]
    tokens = [t for t in tokens if t]
    if len(tokens) > 2:
        # Drop single-letter middle initials: "david a zinsner" → "david zinsner"
        tokens = [tokens[0]] + [t for t in tokens[1:-1] if len(t) > 1] + [tokens[-1]]
    if len(tokens) >= 2:
        tokens[0] = FIRST_NAME_FORMS.get(tokens[0], tokens[0])
    key = " ".join(tokens)
    return PERSON_ALIASES.get(key, key)


def person_id(name: str) -> str:
    return "PERSON-" + re.sub(r"[^a-z0-9]+", "-", person_key(name)).strip("-").upper()


# Words that mark a body or role, not a person ("Board of Directors", "Audit Committee")
_NOT_A_PERSON = {"board", "directors", "committee", "company", "corporation", "officers", "management", "council"}


def is_full_name(name: str) -> bool:
    """A usable person name has at least a first and last name, and isn't a body or role."""
    words = person_key(name).split()
    return len(words) >= 2 and not (set(words) & _NOT_A_PERSON)


def surname(name: str) -> str:
    parts = person_key(name).split()
    return parts[-1] if parts else ""


@dataclass
class CompanyRef:
    """Canonical company, one per ticker."""
    ticker: str
    name: str
    aliases: List[str] = field(default_factory=list)
    # aliases that are also ordinary words ("Cadence", "Lam"): matched only as written
    exact_case: List[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return f"COMPANY-{self.ticker}"

    def match_flags(self, alias: str) -> int:
        """Regex flags for finding this alias in text: tickers and word-like names as written, others in any case."""
        return 0 if (alias.isupper() and len(alias) <= 5) or alias in self.exact_case else re.IGNORECASE


def _company_aliases(name: str, ticker: str) -> List[str]:
    base = re.sub(r"[,.]", "", name)
    short = re.sub(r"\b(Corporation|Corp|Incorporated|Inc|Company|Co|Ltd|Limited|Holdings|Technology|Technologies)\b", "", base)
    short = re.sub(r"\s+", " ", short).strip()
    aliases = {name, base, short, ticker}
    return sorted(a for a in aliases if a)


ALIASES_FILENAME = "company_aliases.json"


def load_companies(manifest_path: Path) -> Dict[str, CompanyRef]:
    """Canonical companies from the filing manifest, keyed by ticker.

    Aliases are derived from the registered name and ticker; the names a company goes by that
    cannot be derived ("Cadence", "onsemi", "TI") come from company_aliases.json next to the manifest.
    """
    records = json.loads(manifest_path.read_text(encoding="utf-8"))
    try:
        extra = json.loads(manifest_path.with_name(ALIASES_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        extra = {}
    companies: Dict[str, CompanyRef] = {}
    for rec in records:
        ticker = rec["ticker"].upper()
        if ticker not in companies:
            more = extra.get(ticker, {})
            aliases = sorted(set(_company_aliases(rec["company"], ticker)) | set(more.get("aliases", [])))
            companies[ticker] = CompanyRef(ticker, rec["company"], aliases, list(more.get("exact_case", [])))
    return companies


def resolve_surnames(names: Iterable[str]) -> Dict[str, Optional[str]]:
    """Map each name to a full name from the same set.

    "Mr. Huang" becomes "Jen-Hsun Huang" when exactly one full name in the set
    has that surname; a surname-only name with no unique match maps to None
    (dropped — it can't be attributed safely).
    """
    names = list(names)
    full_by_surname: Dict[str, List[str]] = {}
    for n in names:
        if is_full_name(n):
            full_by_surname.setdefault(surname(n), []).append(n)
    resolved: Dict[str, Optional[str]] = {}
    for n in names:
        if is_full_name(n):
            # "Kian Low" next to "Check Kian Low": the two-word name is the longer
            # name without its first word — the same person, when that is unambiguous
            key = person_key(n).split()
            longer = {
                person_key(m) for m in full_by_surname.get(surname(n), [])
                if len(key) == 2 and person_key(m).split()[-2:] == key and len(person_key(m).split()) > 2
            }
            if len(longer) == 1:
                longer_key = longer.pop()
                resolved[n] = next(m for m in full_by_surname[surname(n)] if person_key(m) == longer_key)
            else:
                resolved[n] = n
        else:
            matches = {person_key(m) for m in full_by_surname.get(surname(n), [])}
            resolved[n] = full_by_surname[surname(n)][0] if len(matches) == 1 else None
    return resolved

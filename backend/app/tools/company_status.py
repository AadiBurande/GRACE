"""
Companies whose filings in the corpus stop at a known event.

Skyworks and Qorvo merged on 2026-10-05; the corpus holds their pre-merger
filings only. For such a company "the latest filing" is not the present: facts
are worded "reported in filings through <date of its last filing in the corpus>",
and answers that rest on its filings carry a note saying so.

The companies and events are data (data/metadata/company_status.json); the
"through" date is the company's latest filing date in the manifest.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional

_METADATA = Path(__file__).resolve().parents[3] / "data" / "metadata"
STATUS_PATH = _METADATA / "company_status.json"
MANIFEST_PATH = _METADATA / "manifest.json"

_DOC_TICKER = re.compile(r"^DOC-([A-Z.]+)-")


@lru_cache(maxsize=1)
def _status() -> Dict[str, Dict[str, str]]:
    """ticker → {name, event, filings_through}; empty when no company is flagged."""
    try:
        flagged = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: Dict[str, Dict[str, str]] = {}
    for ticker, info in flagged.items():
        own = [r for r in manifest if r["ticker"].upper() == ticker.upper()]
        if own:
            out[ticker.upper()] = {"name": own[0]["company"], "event": info.get("event", ""),
                                   "filings_through": max(r["filing_date"] for r in own)}
    return out


def filings_through(company: Optional[str]) -> Optional[str]:
    """The last filing date of a flagged company, given its ticker or name; None for any other company."""
    if not company:
        return None
    key = company.strip().lower()
    for ticker, info in _status().items():
        if key in (ticker.lower(), info["name"].lower()):
            return info["filings_through"]
    return None


def _mentions(text: str, ticker: str, name: str) -> bool:
    """The question names the company (first word of its name, any case) or its ticker (upper case)."""
    return bool(re.search(rf"\b{re.escape(name.split()[0])}\b", text, re.IGNORECASE)
                or re.search(rf"\b{re.escape(ticker)}\b", text))


def coverage_notes(question: str, document_ids: Iterable[str] = ()) -> List[str]:
    """One note per flagged company that the question names or whose filings the answer cites."""
    cited = {m.group(1) for d in document_ids if d and (m := _DOC_TICKER.match(d))}
    notes = []
    for ticker, info in _status().items():
        if ticker in cited or _mentions(question, ticker, info["name"]):
            event = f" ({info['event']})" if info["event"] else ""
            notes.append(f"Note: for {info['name']}, this is as reported in filings through "
                         f"{info['filings_through']}{event}.")
    return notes


def with_coverage_note(answer: str, question: str, document_ids: Iterable[str] = ()) -> str:
    """The answer followed by the notes that apply; unchanged when none does."""
    notes = [n for n in coverage_notes(question, document_ids) if n not in answer]
    return answer + "\n\n" + "\n".join(notes) if notes else answer

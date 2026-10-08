"""
Auditor of record, read from a 10-K's own audit report — no model involved.

Every 10-K carries the report of its independent registered public accounting
firm. The report is signed ("/s/ KPMG LLP"), states since when the firm has
audited the company ("We have served as the Company's auditor since 2002.")
and the filing gives the firm's PCAOB ID. Those three are matched with
patterns; a fact is produced only when the signature is found, and it keeps
the sentence it came from.

A filing can hold two signed reports when the auditor changed (the new firm's
report on the current year, the former firm's on earlier years). The current
auditor is the firm signing next to the "auditor since" sentence; the other
is returned as a former auditor.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_ZERO_WIDTH = re.compile("[​‌‍﻿]")
_FIRM = r"[A-Z][A-Za-z&.,' -]{2,60}?(?:LLP|L\.L\.P\.|LLC|P\.C\.)"
_SIGNATURE = re.compile(rf"/\s*[sS]\s*/\s*({_FIRM})")          # "/s/ KPMG LLP", "/ S / KPMG LLP"
# "We have served as the Company's auditor since 2002." / "We or our predecessor firms have served as …"
_SINCE = re.compile(
    r"have served as (?:the |our )?(?:Company|Corporation|Registrant)?(?:[’']s)? ?auditors? "
    r"(?:consecutively )?since (\d{4})", re.IGNORECASE)
# The signature closes the audit report, whatever section label the chunk carries
AUDIT_REPORT = "Report of Independent Registered Public Accounting Firm"
_PCAOB = re.compile(r"PCAOB ID(?: No\.?| Number)?:?\s*(\d{2,5})", re.IGNORECASE)
# Firm named as the auditor without a "/s/" (some filings render the signature as plain text)
_NAMED = re.compile(
    rf"({_FIRM})\s*,?\s*(?:an |our |the Company[’']s )?independent registered public accounting firm", re.IGNORECASE)


def _clean(text: str) -> str:
    return " ".join(_ZERO_WIDTH.sub("", text).split())


def find_auditor(chunks: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The auditor a 10-K's audit report names, from its parent chunks; None when no firm is found.

    Returns name, auditor_since (year or None), pcaob_id (or None), former (other firms that signed
    a report in the filing), and the source: chunk_id, section and the quoted sentence. The section is
    the audit report when the firm was found by its signature there; otherwise the chunk's own label.
    """
    signed: List[Dict[str, Any]] = []       # every signature, in reading order
    since: List[Dict[str, Any]] = []
    pcaob: List[str] = []
    named: List[Dict[str, Any]] = []
    for order, chunk in enumerate(c for c in chunks if c.get("is_parent")):
        text = _clean(chunk.get("text", ""))
        base = {"order": order, "chunk_id": chunk.get("chunk_id", ""), "section": chunk.get("section", ""), "text": text}
        signed += [{**base, "name": m.group(1).strip(), "pos": m.start(), "section": AUDIT_REPORT}
                   for m in _SIGNATURE.finditer(text)]
        since += [{**base, "year": m.group(1), "pos": m.start()} for m in _SINCE.finditer(text)]
        named += [{**base, "name": m.group(1).strip(), "pos": m.start()} for m in _NAMED.finditer(text)]
        pcaob += _PCAOB.findall(text)

    def nearest(candidates: List[Dict[str, Any]], anchor: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        same = [c for c in candidates if c["order"] == anchor["order"]]
        if same:
            return min(same, key=lambda c: abs(c["pos"] - anchor["pos"]))
        near = [c for c in candidates if abs(c["order"] - anchor["order"]) == 1]
        return near[0] if near else None

    current = anchor = None
    if since:
        anchor = since[-1]                   # the report on the latest year comes with the "since" sentence
        current = nearest(signed, anchor) or nearest(named, anchor)
    if current is None and signed:
        names = [s["name"] for s in signed]
        current = max(signed, key=lambda s: names.count(s["name"]))
    if current is None and named:
        names = [n["name"].lower() for n in named]
        current = max(named, key=lambda n: names.count(n["name"].lower()))
    if current is None:
        return None

    quote_from = anchor if anchor and anchor["order"] == current["order"] else current
    start = max(0, min(current["pos"], quote_from["pos"]) - 20)
    end = max(current["pos"] + len(current["name"]) + 6, quote_from["pos"] + 75)
    former = sorted({s["name"] for s in signed if s["name"].lower() != current["name"].lower()})
    return {
        "name": current["name"],
        "auditor_since": anchor["year"] if anchor else None,
        "pcaob_id": max(set(pcaob), key=pcaob.count) if pcaob else None,
        "former": former,
        "chunk_id": current["chunk_id"],
        "section": current["section"],
        "quote": current["text"][start:end].strip(),
    }

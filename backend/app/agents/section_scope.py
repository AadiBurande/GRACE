"""
Which sections of a 10-K a text search should look in first.

A 10-K says different things in different places: what the company makes and
how it competes in Item 1, what could go wrong in Item 1A, why the numbers
moved in Item 7, the statements and their notes in Item 8. With reliable
section labels on every chunk (app/ingestion/sections.py) the planner names
the sections that fit a sub-question, and retrieval draws candidates from
them in addition to its usual search — the reranker still chooses the final
passages, so a passage elsewhere that answers better is not lost.

The mapping is by topic, from the sub-question's own wording:

  risks, exposure, dependence          → Item 1A
  products, technology, innovation,
  strategy, competition, operations    → Item 1, Item 7
  results and what drove them,
  liquidity, outlook                   → Item 7, Item 8
  accounting policies, notes, tables
  (segments, customers, geography)     → Item 8, Item 7

A sub-question that fits none of these is not scoped. Proxy statements are not
scoped (their sections are labelled, but less reliably).
"""

from __future__ import annotations

import re
from typing import List, Tuple

ITEM_1, ITEM_1A, ITEM_7, ITEM_8 = "Item 1", "Item 1A", "Item 7", "Item 8"

# (wording, sections) — every rule that matches contributes, in this order
_RULES: List[Tuple[re.Pattern, Tuple[str, ...]]] = [
    (re.compile(r"\brisks?\b|\brisk factors?\b|\bthreat\w*|\bvulnerab\w+|\bexpos(?:ed|ure)\b|\buncertaint\w+|"
                r"\bdepend(?:s|ent|ence|ency)?\s+on\b|\breliance\b|\brel(?:y|ies)\s+on\b|\bcould (?:harm|hurt|adversely)"),
     (ITEM_1A,)),
    (re.compile(r"\bproducts?\b|\bproduct lines?\b|\bofferings?\b|\bplatforms?\b|\btechnolog\w+|\binnovat\w+|"
                r"\bstrateg\w+|\bfocus\w*|\bpriorit\w+|\bbusiness model\b|\bcompet\w+|\brivals?\b|\bmarkets? (?:it|they) serve|"
                r"\bend markets?\b|\bmanufactur\w+|\bfoundr\w+|\bsuppliers?\b|\bsupply chain\b|\bemployees\b|"
                r"\bhuman capital\b|\bworkforce\b|\bdivisions?\b|\bwhat does .{1,40} (?:do|make|sell|offer)\b|"
                r"\bintellectual property\b|\bpatents?\b|\bprocess nodes?\b"),
     (ITEM_1, ITEM_7)),
    (re.compile(r"\bwhy\b|\bdr[io]ve[ns]?\b|\bdrivers?\b|\breasons?\b|\bresults of operations\b|\bliquidity\b|"
                r"\bcapital expenditures?\b|\boutlook\b|\bexpect\w*|\bgr[eo]w\w*|\bincreas\w+|\bdecreas\w+|\bdeclin\w+|"
                r"\bmargins?\b|\brevenues?\b|\bnet sales\b|\bdemand\b|\bbacklog\b|\bshare repurchas\w+|\bdividends?\b"),
     (ITEM_7, ITEM_8)),
    (re.compile(r"\baccounting polic\w+|\brevenue recognition\b|\bfair value\b|\bgoodwill\b|\bimpairment\w*|\bleases?\b|"
                r"\btax rate\b|\bincome tax\w*|\bdebt\b|\bnotes? (?:due|payable)\b|\bsegment (?:revenue|information|results)\b|"
                r"\bby segment\b|\bcustomers?\b|\bdistributors?\b|\baccounted for\b|\bgeograph\w+|\bby region\b|"
                r"\binventor(?:y|ies)\b|\bstock-based compensation\b|\bacquisitions?\b|\bacquired\b"),
     (ITEM_8, ITEM_7)),
]
MAX_SECTIONS = 3


def sections_for(question: str) -> List[str]:
    """The 10-K sections (as section groups) to search first for this question; [] = no scope."""
    q = question.lower()
    sections: List[str] = []
    for pattern, groups in _RULES:
        if pattern.search(q):
            sections += [g for g in groups if g not in sections]
    return sections[:MAX_SECTIONS]

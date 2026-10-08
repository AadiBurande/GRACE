"""
Who is the same person across companies.

Within one company a person is identified by name — first and last name, with
nicknames and middle initials folded together (entity_resolution.person_key).
Across companies a shared name is not enough: Gregory S. Smith is Teradyne's
chief executive, Gregory D. Smith a director of Intel. Two companies' people
with the same name are treated as one person only when the filings say so:

  - their middle initials do not conflict, and
  - a filing of one company ties the person to the other company, in one of
    two ways. Either the other company is named in the person's own passage —
    a director's biography lists the other boards served on; the passage runs
    from the person's name to the next name of someone else at that company.
    Or a sentence about "Mr./Ms./Dr. <surname>" says where they came from or
    serve ("his role as Chief Accounting Officer of Advanced Micro Devices"),
    when no one else at the company has that surname.

Anything else stays two people (two Person nodes), and the decision is
recorded with its reason and, for a match, the sentence it rests on.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from app.graph.entity_resolution import FIRST_NAME_FORMS, CompanyRef, clean_person_name, person_id, person_key

PASSAGE_MAX = 2500          # a biography follows the name it starts with, and ends at the next person's
SENTENCE_REACH = 220        # "Mr. Carter … his role as Chief Accounting Officer of <company>"
_HONORIFIC = r"\b(?:Mr|Ms|Mrs|Dr|Prof)\.?\s+"
# the words that attach a person to a company; a bare list of peer companies has none of them
_AFFILIATION = r"\b(?:of|at|from|with|joined|joining|join|left|leaving)\s+(?:the\s+)?"
_ZERO_WIDTH = re.compile("[​‌‍﻿]")


def middle_initials(names: Iterable[str]) -> Set[str]:
    """Middle initials (or the first letters of middle names) in a person's display names."""
    initials: Set[str] = set()
    for name in names:
        tokens = [t.strip(".") for t in clean_person_name(name).split()]
        initials |= {t[0].upper() for t in tokens[1:-1] if t and t[0].isalpha()}
    return initials


def _name_regex(names: Iterable[str]) -> Optional[str]:
    """The person's name as it may be written: any known first-name form, then the surname close behind."""
    firsts: Set[str] = set()
    last = ""
    for name in names:
        tokens = clean_person_name(name).split()
        if len(tokens) < 2:
            continue
        first, last = tokens[0].strip(".").lower(), tokens[-1]
        formal = FIRST_NAME_FORMS.get(first, first)
        firsts |= {first, formal} | {nick for nick, full in FIRST_NAME_FORMS.items() if full == formal}
    if not firsts or not last:
        return None
    alternatives = "|".join(sorted(re.escape(f) for f in firsts))
    return rf"\b(?:{alternatives})\b[\w.\s’'\"()-]{{0,30}}?\b{re.escape(last)}\b"


def _surname(names: Iterable[str]) -> str:
    for name in names:
        tokens = clean_person_name(name).split()
        if len(tokens) >= 2:
            return tokens[-1]
    return ""


def surname_mention(names: Iterable[str], text: str, other: CompanyRef,
                    colleagues: Iterable[Iterable[str]] = ()) -> Optional[str]:
    """The sentence, if any, that attaches "Mr./Ms./Dr. <surname>" to the other company.

    Only when nobody else at this company shares the surname, and only when the company follows
    a word of affiliation (of, at, from, with, joined, left) with no other person named in between.
    """
    surname = _surname(names)
    if not surname or any(_surname(c).lower() == surname.lower() for c in colleagues):
        return None
    aliases = [(a, other.match_flags(a)) for a in other.aliases if len(a) >= 3]
    for mention in re.finditer(rf"{_HONORIFIC}{re.escape(surname)}\b", text):
        reach = text[mention.end():mention.end() + SENTENCE_REACH]
        someone_else = re.search(_HONORIFIC + r"[A-Z]", reach)
        if someone_else:
            reach = reach[:someone_else.start()]
        for alias, flags in aliases:
            hit = re.search(rf"{_AFFILIATION}{re.escape(alias)}(?![\w-])", reach, flags)
            if hit:
                return " ".join((mention.group(0) + reach[:hit.end() + 40]).split())
    return None


def cross_mention(names: Iterable[str], text: str, other: CompanyRef,
                  colleagues: Iterable[Iterable[str]] = ()) -> Optional[str]:
    """The passage, if any, where the text names the other company in this person's own passage.

    colleagues: the display names of the other people at the company whose filing this is; the
    next mention of one of them ends the passage, so a neighbour's biography is not read as this
    person's.
    """
    colleagues = [list(c) for c in colleagues]
    regex = _name_regex(names)
    if regex is None:
        return None
    others = [r for r in (_name_regex(c) for c in colleagues) if r]
    next_person = re.compile("|".join(f"(?:{r})" for r in others), re.IGNORECASE) if others else None
    aliases = [(a, other.match_flags(a)) for a in other.aliases if len(a) >= 3]
    for mention in re.finditer(regex, text, re.IGNORECASE):
        end = mention.end() + PASSAGE_MAX
        if next_person is not None:
            following = next_person.search(text, mention.end(), end)
            if following:
                end = following.start()
        passage = text[mention.start():end]
        hits = [h for h in (re.search(rf"(?<![\w-]){re.escape(a)}(?![\w-])", passage, flags) for a, flags in aliases) if h]
        if hits:
            hit = min(hits, key=lambda h: h.start())
            name_len = mention.end() - mention.start()
            lead = passage[:name_len] + (" … " + passage[max(name_len, hit.start() - 160):hit.end() + 80]
                                         if hit.start() - 160 > name_len else passage[name_len:hit.end() + 80])
            return " ".join(lead.split())
    return None


def resolve_identities(
    holders: Dict[str, Dict[str, Set[str]]],
    companies: Dict[str, CompanyRef],
    filing_texts: Callable[[str], List[Tuple[str, str]]],
) -> Dict[str, Any]:
    """Decide, for every name held at several companies, which holders are one person.

    holders: person key → {ticker: display names seen at that company}.
    filing_texts(ticker): that company's filings as (document id, text).
    Returns {"ids": {(ticker, key): node id}, "decisions": [...]} — one decision per pair of
    companies sharing a name, with same / reason / document_id / quote.
    """
    ids: Dict[Tuple[str, str], str] = {}
    decisions: List[Dict[str, Any]] = []
    people_at: Dict[str, Dict[str, Set[str]]] = {}
    for key, by_ticker in holders.items():
        for ticker, names in by_ticker.items():
            people_at.setdefault(ticker, {})[key] = names
    for key, by_ticker in sorted(holders.items()):
        tickers = sorted(by_ticker)
        base = person_id(next(iter(by_ticker[tickers[0]])))
        if len(tickers) == 1:
            ids[(tickers[0], key)] = base
            continue
        group = {t: t for t in tickers}                 # union-find: ticker → representative

        def find(t: str) -> str:
            while group[t] != t:
                t = group[t]
            return t

        for i, a in enumerate(tickers):
            for b in tickers[i + 1:]:
                decision: Dict[str, Any] = {"key": key, "tickers": [a, b],
                                            "names": sorted(by_ticker[a] | by_ticker[b])}
                mi_a, mi_b = middle_initials(by_ticker[a]), middle_initials(by_ticker[b])
                if mi_a and mi_b and not (mi_a & mi_b):
                    decision.update(same=False, reason=f"middle initials differ ({'/'.join(sorted(mi_a))} at {a}, "
                                                       f"{'/'.join(sorted(mi_b))} at {b})")
                else:
                    evidence = None
                    # the person's own passage first, in either company's filings; then a sentence by surname
                    for search in (cross_mention, surname_mention):
                        for own, other in ((a, b), (b, a)):
                            if other not in companies:
                                continue
                            colleagues = [names for k, names in people_at[own].items() if k != key]
                            for document_id, text in filing_texts(own):
                                quote = search(by_ticker[own], _ZERO_WIDTH.sub("", text), companies[other], colleagues)
                                if quote:
                                    evidence = (document_id, quote)
                                    break
                            if evidence:
                                break
                        if evidence:
                            break
                    if evidence:
                        decision.update(same=True, reason="a filing ties this person to the other company",
                                        document_id=evidence[0], quote=evidence[1])
                        group[find(a)] = find(b)
                    else:
                        decision.update(same=False, reason="no filing ties this person to the other company")
                decisions.append(decision)
        for decision in decisions:
            a, b = decision["tickers"]
            if decision["key"] == key and not decision["same"] and find(a) == find(b):
                if decision["reason"].startswith("middle initials differ"):
                    decision["conflict"] = True        # linked through a third company all the same: needs a look
                else:
                    decision.update(same=True, reason="each is linked to the same person at another company")
        components: Dict[str, List[str]] = {}
        for t in tickers:
            components.setdefault(find(t), []).append(t)
        for members in components.values():
            # one person everywhere keeps the plain id; a name shared by different people is qualified by company
            node_id = base if len(components) == 1 else f"{base}--{min(members)}"
            for t in members:
                ids[(t, key)] = node_id
    return {"ids": ids, "decisions": decisions}


def holders_from_snapshots(snapshots: Iterable[Any]) -> Dict[str, Dict[str, Set[str]]]:
    """person key → {ticker: display names}, from filing snapshots (objects or dicts)."""
    holders: Dict[str, Dict[str, Set[str]]] = {}
    for snap in snapshots:
        get = snap.get if isinstance(snap, dict) else lambda k, s=snap: getattr(s, k)
        for name in list(get("ceo")) + list(get("executives")) + list(get("directors")):
            holders.setdefault(person_key(name), {}).setdefault(get("ticker"), set()).add(name)
    return holders

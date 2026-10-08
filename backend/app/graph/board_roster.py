"""
Board and officer rosters — the lists a filing itself gives, checked against its own count.

The general leadership prompt (leadership.py) asks for every leader and role in a
passage; on director tables and nominee lists the local model then returns one or
two names out of nine. Asked only "who is on the board here?", the same model
returns the whole list. This module runs that narrower question:

  directors  from a proxy's roster passages (nominee tables, the list of nominees
             to vote on, independence determinations, committee tables)
  officers   from the "Executive Officers" table of a 10-K — or of the proxy when
             the 10-K incorporates that section by reference

and validates the board against the proxy's own statement of its size ("elect the
following nine individuals", "the Board consists of seven members"):

  complete   exactly the stated number of people are named as directors in two or
             more passages — or one passage lists exactly that many — and anyone
             else is named in a single passage only.
             Only a complete board may end a director's tenure (temporal.py).
  incomplete the stated number was not reached, or the proxy states none.
             The names found may add board seats but end none.

A proxy counts its nominees, yet names every current director — including those it says
are not standing for re-election. Those statements are read (not_standing) and the people
set aside, so that eleven nominees plus three retiring directors is eleven, not fourteen.
Anyone named in a single passage gets a second look in other passages that name them, so a
director whose biography sits on a page of its own is not mistaken for a stray name.

Raw model answers are cached per chunk (roster_cache.json next to chunks.json);
grounding and the choice of the board are applied on the way out.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.graph.entity_resolution import clean_person_name, is_full_name, person_key, resolve_surnames, surname
from app.llm.provider import get_llm_provider
from app.utils.logging import get_logger

logger = get_logger(__name__)

CACHE_FILENAME = "roster_cache.json"
CHUNK_CHAR_LIMIT = 7000
MAX_DIRECTOR_CHUNKS = 12
SECOND_LOOK_PER_PERSON = 3          # more passages for a director named in only one
MAX_SECOND_LOOK_CHUNKS = 15
MAX_OFFICER_CHUNKS = 8

_ZERO_WIDTH = re.compile("[​‌‍﻿]")


def clean_text(text: str) -> str:
    """Filing text without the zero-width characters and padding that flattened tables are full of."""
    return re.sub(r"[ \t]+", " ", _ZERO_WIDTH.sub("", text).replace(" ", " "))


# ── What the proxy says about its own board ──────────────────────────────────

_NUMBERS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
_N = r"(?P<n>" + "|".join(_NUMBERS) + r"|\d{1,2})"
_ANY_N = r"(?:" + "|".join(_NUMBERS) + r"|\d{1,2})"
# People standing for election: "elect the following nine individuals", "our nine director nominees"
_NOMINEE_PATTERNS = (
    re.compile(rf"\belect(?:ion of|ing)?\s+(?:the\s+)?(?:following\s+)?(?:our\s+)?{_N}\s*(?:\(\d+\)\s*)?"
               rf"(?:individuals|directors|director nominees|nominees|persons|members|candidates)", re.IGNORECASE),
    # "Nine incumbent directors are nominated", "nominated the following 11 current directors",
    # "11 directors will stand for election"
    re.compile(rf"\b{_N}\s+(?:incumbent\s+|current\s+)?directors\s+(?:are|were|have been)\s+nominated", re.IGNORECASE),
    re.compile(rf"\bnominated\s+(?:the\s+)?(?:following\s+)?{_N}\s+(?:individuals|current directors|directors|persons|"
               rf"nominees|candidates)", re.IGNORECASE),
    re.compile(rf"\b{_N}\s+directors\s+will\s+stand\s+for\s+election", re.IGNORECASE),
    re.compile(rf"\b{_N}\s*(?:\(\d+\)\s*)?director\s+nominees\b", re.IGNORECASE),
    re.compile(rf"\b{_N}\s*(?:\(\d+\)\s*)?nominees\s+(?:for (?:election|director)|named|listed|to (?:our|the) board)",
               re.IGNORECASE),
)
# Size of the whole board: "the Board consists of seven members", "six of our seven directors"
_BOARD_PATTERNS = (
    re.compile(rf"\bboard(?: of directors)?\s+(?:currently\s+|presently\s+)?(?:consists of|comprises|has|"
               rf"is\s+(?:currently\s+|presently\s+)?(?:comprised|composed)\s+of)\s+{_N}\s+(?:members|directors)",
               re.IGNORECASE),
    re.compile(rf"\b{_ANY_N}\s+of\s+(?:our|the)\s+{_N}\s+(?:current\s+)?(?:directors|director nominees|nominees|"
               rf"members of (?:our|the) board|board members)", re.IGNORECASE),
    re.compile(rf"\b(?:size of (?:our|the) board|number of directors)[^.]{{0,60}}?\bat\s+{_N}\b", re.IGNORECASE),
)
# A classified (staggered) board elects only one class a year: the nominees are not the whole board
_CLASSIFIED = re.compile(
    r"\bclass (?:i{1,3}|[123]) directors?\b|\bcontinuing directors\b|directors continuing in office|classified board",
    re.IGNORECASE)


_FIGURE_LEAD = re.compile(r"(?:\bthe|\bof|\bour|\ball|\belect|\belects|\belecting|\bfollowing|\bhas|\bat|\(|,)\s*$",
                          re.IGNORECASE)


def _mode(text: str, patterns: Tuple[re.Pattern, ...], min_support: int) -> Optional[int]:
    """The number the patterns find most often — None unless it clearly leads and is found often enough."""
    votes: Counter = Counter()
    for pattern in patterns:
        for hit in pattern.finditer(text):
            raw = hit.group("n").lower()
            # A figure counts only where a sentence leads up to it ("elect the 9 nominees",
            # "eight (8) directors"); "PAGE 6 Director nominees" is a page number before a heading
            if raw.isdigit() and not _FIGURE_LEAD.search(text[max(0, hit.start("n") - 14):hit.start("n")]):
                continue
            n = _NUMBERS.get(raw, int(raw) if raw.isdigit() else 0)
            if 3 <= n <= 20:
                votes[n] += 1
    ranked = votes.most_common(2)
    if not ranked or ranked[0][1] < min_support:
        return None
    if len(ranked) > 1 and ranked[1][1] * 2 > ranked[0][1]:      # no clear leader
        return None
    return ranked[0][0]


def stated_board_size(text: str) -> Dict[str, Any]:
    """How many directors the proxy says it has: nominees, whole board, and the count to expect in its list.

    The expected count is the number of nominees — the list the proxy puts to the vote — except
    on a classified board, where only one class stands for election and the whole board counts.
    """
    text = " ".join(clean_text(text).split())
    nominees = _mode(text, _NOMINEE_PATTERNS, min_support=2)
    board = _mode(text, _BOARD_PATTERNS, min_support=1)
    classified = len(_CLASSIFIED.findall(text)) >= 3
    expected = board if classified else (nominees if nominees is not None else board)
    return {"nominees": nominees, "board": board, "classified": classified, "expected": expected}


# ── Which passages hold a roster ─────────────────────────────────────────────

_DIRECTOR_CUES = (
    (re.compile(r"\bnominees?\b", re.IGNORECASE), 1),
    (re.compile(r"director since", re.IGNORECASE), 3),
    (re.compile(r"election of directors", re.IGNORECASE), 2),
    (re.compile(r"\bindependent\b", re.IGNORECASE), 1),
    (re.compile(r"nominees:", re.IGNORECASE), 4),                 # the list of nominees to vote on
    (re.compile(r"\bcommittee\b", re.IGNORECASE), 1),
)
# "Information about our executive officers as of February 9, 2026 is set forth below. Name Age Position" —
# not the "named executive officers" of the compensation tables, which include people who have left
_OFFICER_ROSTER = re.compile(
    r"(?<!named )executive officers\b.{0,260}?(?:name\W{1,12}age|age\W{1,12}(?:position|title))"
    r"|biographical information regarding (?:our |the )?executive officers"
    r"|current executive officers are as follows"
    # the section under its own heading — "Information About Our Executive Officers Name Current Title Age",
    # "… (continued)" on its later pages — but not a reference to that heading from elsewhere in the filing
    r"|information about (?:our |the )?executive officers\W{0,3}\s*(?:\(continued\)|name\b|our executive officers\b|the following\b)"
    r"|(?:presents|sets? forth) information about our executive officers"
    r"|executive officers \(and their ages[^)]{0,60}\) are as follows",
    re.IGNORECASE | re.DOTALL)
# Last resort, proxies only: the list that introduces the compensation discussion —
# "we refer to the “Named Executive Officers” listed below. Name Title …". It can include
# someone who has left; a title saying so ("Former …") drops that person in grounding.
_NEO_LIST = re.compile(
    r"named executive officers\W{0,3}\s*(?:listed|identified|set forth) below\W{1,4}\s*name\W{1,6}(?:title|position)",
    re.IGNORECASE)
OFFICER_TABLE, NEO_LIST = "executive-officer table", "named-executive-officers list"


def director_roster_score(text: str) -> int:
    return sum(min(len(pattern.findall(text)), 5) * weight for pattern, weight in _DIRECTOR_CUES)


def _score_near(name: str, text: str) -> int:
    """How much director wording surrounds the name in this passage (-1 when the name is not in it).

    A biography ("Lip-Bu Tan … Director Since: 2025 … Committees") scores high; the same name in a
    share-ownership or pay table does not.
    """
    tokens = name.split()
    if len(tokens) < 2:
        return -1
    pattern = rf"(?<![A-Za-z]){re.escape(tokens[0])}\b[\w.\s’'\"()-]{{0,30}}?\b{re.escape(tokens[-1])}(?![A-Za-z])"
    best = -1
    for m in re.finditer(pattern, text, re.IGNORECASE):
        best = max(best, director_roster_score(text[max(0, m.start() - 200):m.end() + 600]))
    return best


def select_director_chunks(chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The parent chunks most likely to list the board, best first."""
    scored = [(director_roster_score(c.get("text", "")), i, c) for i, c in enumerate(chunks) if c.get("is_parent")]
    scored = [t for t in scored if t[0] >= 3]
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [c for _, _, c in scored[:MAX_DIRECTOR_CHUNKS]]


_OFFICER_TITLE = re.compile(r"\b(?:vice president|chief \w+ officer|general counsel|president)", re.IGNORECASE)
OFFICER_PAGES_ON = 2            # how far an officer section is followed past the passage it starts in
_OVERLAP_PROBE, _OVERLAP_WITHIN = 80, 2500


def _following(chunk: Dict[str, Any], parents: List[Dict[str, Any]]) -> Optional[Tuple[Dict[str, Any], str]]:
    """The passage that continues this one, and the part of it that is new.

    Consecutive passages overlap: the end of one is found near the start of the next.
    """
    probe = chunk.get("text", "")[-_OVERLAP_PROBE:]
    if len(probe) < _OVERLAP_PROBE:
        return None
    for other in parents:
        if other["chunk_id"] == chunk["chunk_id"]:
            continue
        at = other.get("text", "").find(probe)
        if 0 <= at <= _OVERLAP_WITHIN:
            return other, other["text"][at + len(probe):]
    return None


def select_officer_chunks(chunks: List[Dict[str, Any]], allow_neo_list: bool = False) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """The parent chunks holding the filing's executive-officer table, in reading order, and what they are.

    The biographies under an officer table often run on past the passage the table starts in
    (Qualcomm's begin in the last fifth of one); the passages that continue it are read too, for
    as long as they still read like officer biographies.

    With allow_neo_list (proxies), a filing without such a table falls back to its list of
    named executive officers.
    """
    parents = [(c, clean_text(c.get("text", ""))) for c in chunks if c.get("is_parent")]
    found = [c for c, text in parents if _OFFICER_ROSTER.search(text)]
    if found:
        every = [c for c, _ in parents]
        chosen = {c["chunk_id"]: c for c in found}
        for chunk in found:
            for _ in range(OFFICER_PAGES_ON):
                following = _following(chunk, every)
                if following is None or len(_OFFICER_TITLE.findall(following[1])) < 2:
                    break
                chunk = following[0]
                chosen.setdefault(chunk["chunk_id"], chunk)
        return list(chosen.values())[:MAX_OFFICER_CHUNKS], OFFICER_TABLE
    if allow_neo_list:
        found = [c for c, text in parents if _NEO_LIST.search(text)]
        if found:
            return found[:1], NEO_LIST
    return [], None


# ── The two narrow questions ─────────────────────────────────────────────────

class _Directors(BaseModel):
    directors: List[str] = Field(default_factory=list)


class _Officer(BaseModel):
    name: str
    title: str = ""


class _Officers(BaseModel):
    officers: List[_Officer] = Field(default_factory=list)


_SYSTEM = "You extract company leadership from SEC filings. Report only what the text states. Respond with valid JSON only."


def directors_prompt(company: str, text: str) -> str:
    return f"""Company: {company}
Document: proxy statement (DEF 14A)

Text:
---
{clean_text(text)[:CHUNK_CHAR_LIMIT]}
---

List every person this text shows as a member of {company}'s Board of Directors or as a nominee for election to it.
Directors appear in: nominee tables (name, age, "director since" year, committees), lists of nominees to vote on, statements that the Board found named people independent, committee member lists, director biographies and director compensation tables.
Do not list: executives who are not directors, people named only as owners of shares, auditors, or people at other companies.
Use full names as written (first and last name). If the text names no directors of {company}, return an empty list.

Return JSON: {{"directors": ["<full name>"]}}"""


def officers_prompt(company: str, text: str) -> str:
    return f"""Company: {company}

Text:
---
{clean_text(text)[:CHUNK_CHAR_LIMIT]}
---

List every person this text shows as a CURRENT executive officer of {company}, with the title as written.
Executive officers appear in tables or lists headed "Executive Officers" (name, age, position) and in their biographies.
Do not list: directors who are not officers, former officers, or people at other companies.
Use full names as written. If the text names no executive officers of {company}, return an empty list.

Return JSON: {{"officers": [{{"name": "<full name>", "title": "<title as written>"}}]}}"""


# ── Grounding and the choice of the board ────────────────────────────────────

def _named_in(name: str, text_lower: str) -> bool:
    """First and last name both in the text as whole words ("Kiddo" is not in a text that says "Kiddoo")."""
    parts = name.lower().split()
    return len(parts) >= 2 and all(
        re.search(rf"(?<![a-z]){re.escape(part)}(?![a-z])", text_lower) for part in (parts[0], parts[-1]))


# ── Directors the proxy says are leaving ─────────────────────────────────────

# Said of someone who will not be on the board after the meeting
_NOT_STANDING = re.compile(
    r"\b(?:not\s+(?:to\s+)?(?:be\s+)?(?:stand(?:ing)?|seek(?:ing)?|run(?:ning)?)\s+for\s+re-?\s?election"
    r"|not\s+(?:been\s+|being\s+)?(?:re-?nominated|nominated)"
    r"|(?:are|is|be)\s+retiring\s+from\s+(?:the|our)\s+board"
    r"|(?:will|would|to)\s+retire\s+from\s+(?:the|our)\s+board"
    r"|retiring\s+at\s+the\s+end\s+of\s+(?:his|her|their)\s+(?:current\s+)?terms?"
    r"|conclud(?:e|ing)\s+(?:his|her|their)\s+service\s+(?:as\s+(?:a\s+)?directors?|on\s+(?:the|our)\s+board))",
    re.IGNORECASE)
# "did not renominate Roy Vallee and Marc N. Casper": the people come after the statement
_NOT_RENOMINATED = re.compile(r"\bnot\s+re-?nominate\s+", re.IGNORECASE)
_SOMEONE = re.compile(r"\b(?:Mr|Ms|Mrs|Dr|Prof|Messrs)\s+[A-Z]|\b[A-Z][a-z]+\s+(?:[A-Z]\s+)?[A-Z][a-z]+")
# Said of someone who has already left — or, now and then, of someone who left and came back
_LEFT = re.compile(
    r"\b(?:(?:retired|resigned|stepped\s+down)\s+from\s+(?:the|our)\s+board"
    # "Mr. Templeton was the chairman of the board and retired from TI on December 31, 2025"
    r"|(?:chair(?:man|woman|person)?|member)\s+of\s+the\s+board\s+and\s+retired\s+from\b)",
    re.IGNORECASE)
_RETIRING_HEADING = re.compile(r"\bretiring\s+directors?\b\W{0,4}", re.IGNORECASE)
_SUBJECT_REACH = 90         # "Mr. Yeary announced in February 2026 his intention to | retire from the Board"
_JOINED = re.compile(r"[\s,]*(?:and|&)?\s*(?:(?:Mr|Ms|Mrs|Dr|Prof)\.?\s*)?")       # "A, B and Dr. C": one subject
_ABBREVIATION = re.compile(r"\b(?:Mr|Ms|Mrs|Dr|Prof|Messrs|Mses|Drs|Jr|Sr|Inc|Corp|Co|Ltd|No|[A-Z])\.")
# "Messrs. Strachan and Switz" is "Mr. Strachan and Mr. Switz"
_SEVERAL = re.compile(r"\b(Messrs|Mses|Drs)\s+((?:[A-Z][\w'’-]+(?:,\s*and\s+|,\s*|\s+and\s+))+[A-Z][\w'’-]+)")
_ONE_OF = {"messrs": "Mr", "mses": "Ms", "drs": "Dr"}
# "… and Strachan (who is not standing for re-election)": said of the last-named person only
_OF_ONE = re.compile(r"\b(?:is|was|has)\b", re.IGNORECASE)
_OF_SEVERAL = re.compile(r"\b(?:are|were|have|they|their|each|both)\b", re.IGNORECASE)


def _each_titled(match: "re.Match[str]") -> str:
    title = _ONE_OF[match.group(1).lower()]
    return re.sub(r"[A-Z][\w'’-]+", lambda surname: f"{title} {surname.group(0)}", match.group(2))


def not_standing(text: str, names: List[str]) -> Tuple[List[str], List[str]]:
    """Which of these people the proxy says are leaving the board: (not standing again, already left).

    The subject of the statement is the name right before it — "Omar Ishrak, Tsu-Jae King Liu, and
    Risa Lavizzo-Mourey are retiring from the Board", "Ms. Myers is not standing for reelection" —
    together with names joined to it by commas or "and"; or the name right after a
    "Retiring Director" heading. A name merely nearby (the next row of a table) is not the
    subject, and neither is a name with someone else between it and the statement
    ("… Harry L. You 1,890 (2) Mr. Fernandez did not stand for re-election").
    """
    # lose the full stops that do not end a sentence ("Mr.", "J."), and give each of "Messrs. A and B" a title
    text = _SEVERAL.sub(_each_titled, _ABBREVIATION.sub(lambda m: m.group(0)[:-1] + " ", clean_text(text)))
    by_key: Dict[str, str] = {}
    for name in names:                      # one entry per person: the longest way the name is written
        if len(name) > len(by_key.get(person_key(name), "")):
            by_key[person_key(name)] = name
    names = list(by_key.values())
    surnames = Counter(surname(n) for n in names)
    patterns = []
    for name in names:
        tokens = name.split()
        if len(tokens) < 2:
            continue
        full = rf"\b{re.escape(tokens[0].rstrip('.'))}\b[\w.\s’'\"()-]{{0,30}}?\b{re.escape(tokens[-1])}\b"
        short = rf"|\b(?:Mr|Ms|Mrs|Dr|Prof)\s+{re.escape(tokens[-1])}\b" if surnames[surname(name)] == 1 else ""
        patterns.append((name, re.compile(full + short, re.IGNORECASE)))

    def mentions(start: int, end: int) -> List[Tuple[int, int, str]]:
        found = [(m.start() + start, m.end() + start, name)
                 for name, pattern in patterns for m in pattern.finditer(text[start:end])]
        return sorted(found)

    def subjects(cue_start: int) -> List[str]:
        found = [m for m in mentions(max(0, cue_start - 400), cue_start) if m[1] <= cue_start]
        if not found:
            return []
        gap = text[found[-1][1]:cue_start]
        if len(gap) > _SUBJECT_REACH or re.search(r"[.!?;]\s+[A-Z“\"]", gap) or _SOMEONE.search(gap):
            return []
        group = [found[-1]]
        if _OF_ONE.search(gap) and not _OF_SEVERAL.search(gap):
            return [found[-1][2]]
        for earlier in reversed(found[:-1]):
            if not _JOINED.fullmatch(text[earlier[1]:group[-1][0]]):
                break
            group.append(earlier)
        return [name for _, _, name in group]

    leaving: Dict[str, set] = {"not_standing": set(), "left": set()}
    for kind, cue in (("not_standing", _NOT_STANDING), ("left", _LEFT)):
        for hit in cue.finditer(text):
            leaving[kind].update(subjects(hit.start()))
    for hit in _RETIRING_HEADING.finditer(text):
        after = mentions(hit.end(), hit.end() + 60)
        if after and after[0][0] - hit.end() <= 3:
            leaving["not_standing"].add(after[0][2])
    for hit in _NOT_RENOMINATED.finditer(text):
        after = mentions(hit.end(), hit.end() + 200)
        end = hit.end()
        for start, stop, name in after:                     # "A and Dr. B": the names that follow, joined
            if not _JOINED.fullmatch(text[end:start]):
                break
            leaving["not_standing"].add(name)
            end = stop
    keys = {kind: {person_key(n) for n in found} for kind, found in leaving.items()}
    going = [n for n in names if person_key(n) in keys["not_standing"]]
    return going, [n for n in names if person_key(n) in keys["left"] and person_key(n) not in keys["not_standing"]]


def ground_names(names: List[str], text: str, resolved: Optional[Dict[str, Optional[str]]] = None) -> List[str]:
    """Full names the passage really contains, cleaned of honorifics, without duplicates.

    A passage that lists surnames only ("Messrs. Adams, Chew and Sohn are independent") counts
    for the full names those surnames resolve to elsewhere in the filing (resolved: name → full
    name, from resolve_names); the surname must be in the passage.
    """
    text_lower, seen, kept = clean_text(text).lower(), set(), []
    for raw in names:
        name = clean_person_name(str(raw))
        full = (resolved or {}).get(name)
        if full and full != name:                  # a surname ("Adams", "Van den hove") given in full elsewhere
            if surname(full) not in text_lower:
                continue
            name = full
        elif not is_full_name(name) or not _named_in(name, text_lower):
            continue
        key = person_key(name)
        if key not in seen:
            seen.add(key)
            kept.append(name)
    return kept


def resolve_names(names: List[str]) -> Dict[str, Optional[str]]:
    """Each name → the full name it stands for within one filing (None when it cannot be told).

    entity_resolution.resolve_surnames handles "Mr. Adams" → "Mark W. Adams". A surname of several
    words ("Van den hove") looks like a full name to it; here it resolves to the one longer name
    that ends with it ("Luc Van den hove").
    """
    names = list(dict.fromkeys(names))
    resolved = resolve_surnames(names)
    keys = {n: person_key(n) for n in names if is_full_name(n)}
    for name, key in keys.items():
        longer = {k for k in keys.values() if k != key and k.endswith(" " + key)}
        if len(longer) == 1:
            target = longer.pop()
            resolved[name] = max((n for n, k in keys.items() if k == target), key=len)
    return resolved


_FORMER = ("former", "retired", "departed", "previously")


def ground_officers(officers: List[Dict[str, Any]], text: str) -> List[Dict[str, str]]:
    """Officers the passage names with a title, former ones dropped."""
    text_lower, seen, kept = clean_text(text).lower(), set(), []
    for o in officers:
        name, title = clean_person_name(str(o.get("name", ""))), str(o.get("title") or "").strip()
        if not title or any(m in title.lower() for m in _FORMER):
            continue
        if not is_full_name(name) or not _named_in(name, text_lower):
            continue
        key = person_key(name)
        if key not in seen:
            seen.add(key)
            kept.append({"name": name, "title": title})
    return kept


def choose_board(answers: List[List[str]], expected: Optional[int],
                 passages: Optional[int] = None) -> Tuple[List[str], bool]:
    """The board from the per-passage answers (best passage first), and whether it is complete.

    Complete, when the proxy states its number of directors N:
      - exactly N people are named in two or more passages; or
      - a passage named exactly N people, and nobody else is named anywhere — or the others
        are each named once and every one of the N at least twice.
    Anyone named in two passages counts: N + 1 such people is not a board of N with a spare,
    whichever of them is named most (a retiring director can be named more often than a new one).
    Otherwise the board is the people named in at least a third of the answering passages (and
    in two or more) — good enough to add a seat, not to end one. passages: the number of
    passages that third is taken of, when second-look passages were added to the answers.
    """
    answers = [a for a in answers if a]
    display: Dict[str, str] = {}
    for answer in answers:
        for name in answer:
            key = person_key(name)
            if len(name) > len(display.get(key, "")):
                display[key] = name
    sets = [frozenset(person_key(n) for n in a) for a in answers]
    votes = Counter(key for s in sets for key in s)
    ranked = votes.most_common()
    if expected:
        twice = [k for k, v in ranked if v >= 2]
        if len(twice) == expected:
            return sorted(display[k] for k in twice), True
        exact = sorted({s for s in sets if len(s) == expected}, key=lambda s: -sum(votes[k] for k in s))
        for candidate in exact:
            outside = [v for k, v in votes.items() if k not in candidate]
            if not outside or (max(outside) == 1 and min(votes[k] for k in candidate) >= 2):
                return sorted(display[k] for k in candidate), True
    need = max(2, round((passages if passages is not None else len(sets)) / 3))
    return sorted(display[k] for k, v in votes.items() if v >= need), False


def board_without_leavers(answers: List[List[str]], expected: Optional[int], going: List[str], left: List[str],
                          passages: Optional[int] = None) -> Tuple[List[str], bool, List[str]]:
    """choose_board, setting aside the directors the proxy says are leaving: (board, complete, set aside).

    Those not standing again are never on the board. Those who "retired from the Board" are set
    aside too — unless the count only works with them, as it does for someone who left and came
    back. If neither reading matches the proxy's count, the board is the people named often
    enough, less those not standing again, and it is incomplete.
    """
    def without(aside: List[str]) -> List[List[str]]:
        keys = {person_key(n) for n in aside}
        return [[n for n in a if person_key(n) not in keys] for a in answers]

    tried: List[List[str]] = []
    for aside in (going + left, going):
        if aside in tried:
            continue
        tried.append(aside)
        board, complete = choose_board(without(aside), expected, passages)
        if complete:
            return board, True, aside
    return choose_board(without(going), expected, passages)[0], False, going


def bracketed_nicknames(text: str) -> Dict[Tuple[str, str], str]:
    """(nickname, surname) → first name, for names the filing writes as 'Kornelis (Neil) Smit'."""
    found: Dict[Tuple[str, str], str] = {}
    for m in re.finditer(r"\b([A-Z][a-z]+)\s*[(“\"]\s*([A-Z][a-z]+)\s*[)”\"]\s*([A-Z][A-Za-z'’-]+)", text):
        found[(m.group(2).lower(), m.group(3).lower())] = m.group(1)
    return found


# ── Per-filing extraction (cached) ───────────────────────────────────────────

def _load_cache(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


async def extract_rosters(
    chunks_dir: Path,
    company: str,
    filing_type: str,
    force: bool = False,
    llm: Any = None,
    progress: Optional[Callable[[str], None]] = None,
    known_leavers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """The filing's board (proxies) and executive officers, with the proxy's own count.

    known_leavers: directors the company's earlier proxies said were leaving. A later proxy still
    names them (fees for part of a year) without saying again that they left; they are set aside
    like anyone who "retired from the Board" — only if the proxy's count then matches.

    Returns {"directors": [...], "directors_complete": bool, "stated": {...}, "not_standing": [...],
    "officers": [{name, title}], "officers_basis": "executive-officer table" | "named-executive-officers list" | None};
    "directors" is None for a 10-K, "officers" is [] when the filing has no such table or list.
    "not_standing" are the directors the proxy names but says are leaving, set aside from the board.
    """
    chunks = json.loads((chunks_dir / "chunks.json").read_text(encoding="utf-8"))
    cache_path = chunks_dir / CACHE_FILENAME
    cache = {} if force else _load_cache(cache_path)
    cache.setdefault("directors", {})
    cache.setdefault("officers", {})
    llm = llm or get_llm_provider()
    is_proxy = filing_type.upper().startswith("DEF")

    async def ask(kind: str, chunk: Dict[str, Any]) -> Optional[list]:
        cid = chunk["chunk_id"]
        if cid in cache[kind]:
            return cache[kind][cid]
        try:
            if kind == "directors":
                out = await llm.generate_structured(prompt=directors_prompt(company, chunk["text"]), output_model=_Directors,
                                                    system_prompt=_SYSTEM, temperature=0.0, max_tokens=700)
                answer: list = list(out.directors)
            else:
                out = await llm.generate_structured(prompt=officers_prompt(company, chunk["text"]), output_model=_Officers,
                                                    system_prompt=_SYSTEM, temperature=0.0, max_tokens=900)
                answer = [o.model_dump() for o in out.officers]
        except Exception as e:  # noqa: BLE001 — not cached, so a rerun retries the chunk
            logger.warning("roster_chunk_failed", kind=kind, chunk_id=cid, error=str(e)[:200])
            return None
        cache[kind][cid] = answer
        cache_path.write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")
        if progress:
            progress(f"{kind} {cid}")
        return answer

    result: Dict[str, Any] = {"directors": None, "directors_complete": None, "stated": None, "not_standing": [],
                              "officers": [], "officers_basis": None}
    if is_proxy:
        text = " ".join(c.get("text", "") for c in chunks if c.get("is_parent"))
        stated = stated_board_size(text)
        nicknames = bracketed_nicknames(clean_text(text))
        raw_answers = []
        for chunk in select_director_chunks(chunks):
            raw = await ask("directors", chunk)
            if raw is not None:
                raw_answers.append((chunk, raw))
        first_round = len([1 for _, raw in raw_answers if raw])

        def formal(raw_name: Any) -> str:
            """'Neil Smit' → 'Kornelis Smit' where the filing itself writes 'Kornelis (Neil) Smit'."""
            name = clean_person_name(str(raw_name))
            tokens = name.split()
            first = nicknames.get((tokens[0].lower(), tokens[-1].lower())) if len(tokens) >= 2 else None
            return " ".join([first] + tokens[1:]) if first else name

        def decide() -> Tuple[List[str], bool, List[str], List[List[str]]]:
            named = [[formal(n) for n in raw] for _, raw in raw_answers]
            resolved = resolve_names([n for names in named for n in names])
            answers = [ground_names(names, chunk["text"], resolved) for (chunk, _), names in zip(raw_answers, named)]
            everyone = list(dict.fromkeys(n for a in answers for n in a))
            going, left = not_standing(text, everyone)
            gone_before = {person_key(n) for n in known_leavers or []} - {person_key(n) for n in going + left}
            left = left + [n for n in dict.fromkeys(everyone) if person_key(n) in gone_before]
            board, complete, aside = board_without_leavers(answers, stated["expected"], going, left, first_round)
            return board, complete, aside, answers

        board, complete, aside, answers = decide()
        if stated["expected"]:
            # Second look: anyone named in one passage only — a director whose biography is on a page
            # of its own, or a stray name — is asked about again in the other passages that name them
            aside_keys = {person_key(n) for n in aside}
            votes = Counter(person_key(n) for a in answers for n in {person_key(x): x for x in a}.values())
            weak = [n for n in dict.fromkeys(n for a in answers for n in a)
                    if votes[person_key(n)] == 1 and person_key(n) not in aside_keys]
            asked = {chunk["chunk_id"] for chunk, _ in raw_answers}
            parents = [c for c in chunks if c.get("is_parent") and c["chunk_id"] not in asked]
            extra: Dict[str, Dict[str, Any]] = {}
            for name in weak:
                scored = [(_score_near(name, clean_text(c.get("text", ""))), i, c) for i, c in enumerate(parents)]
                scored = sorted((t for t in scored if t[0] >= 0), key=lambda t: (-t[0], t[1]))
                for _, _, chunk in scored[:SECOND_LOOK_PER_PERSON]:
                    extra.setdefault(chunk["chunk_id"], chunk)
            for chunk in list(extra.values())[:MAX_SECOND_LOOK_CHUNKS]:
                raw = await ask("directors", chunk)
                if raw is not None:
                    raw_answers.append((chunk, raw))
            if extra:
                board, complete, aside, answers = decide()
        result.update(directors=board, directors_complete=complete, stated=stated, not_standing=aside)

    officers: Dict[str, Dict[str, str]] = {}
    officer_chunks, basis = select_officer_chunks(chunks, allow_neo_list=is_proxy)
    short_names = bracketed_nicknames(clean_text(" ".join(c.get("text", "") for c in officer_chunks)))
    for chunk in officer_chunks:
        raw = await ask("officers", chunk)
        for o in ground_officers(raw or [], chunk["text"]):
            tokens = o["name"].split()
            first = short_names.get((tokens[0].lower(), tokens[-1].lower()))
            if first:                              # "Sesha Varadarajan" is "Seshasayee (Sesha) Varadarajan"
                o = {**o, "name": " ".join([first] + tokens[1:])}
            officers.setdefault(person_key(o["name"]), o)
    result["officers"] = list(officers.values())
    result["officers_basis"] = basis if officers else None
    return result

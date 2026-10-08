"""
Section labels for filing chunks, read from the filing's own headings.

The first labeller (pdf_loader.detect_section) looked at the top of each 3,000-character
"page" for any mention of "Item N" or "board of directors"; a cross-reference was enough to
relabel everything after it (KLA's audit report sat under "Item 12 Security Ownership"), and
the chunker then grouped pages by that label, so chunks are not even in reading order.

This module labels a filing as a whole, from its text in reading order (the text nodes of
the HTML, one per line, exactly as the loader extracts them):

  1. headings are located line by line — for a 10-K the "Item N. Title" headings, with the
     table of contents and any cross-reference index set aside and references inside a
     sentence ("see Item 1A, Risk Factors") ignored; for a proxy the section titles it uses;
  2. every chunk is found again in that text (by passages from its middle) and takes the
     label of the section it falls in.

10-K labels: "Item 1 Business", "Item 1A Risk Factors", "Item 7 MD&A",
"Item 8 Financial Statements", the other items by name, and "Cover and contents" before
Item 1. `section_group` folds them into the five groups retrieval scopes by: Item 1,
Item 1A, Item 7, Item 8, Other. Proxy labels: the sections of PROXY_SECTIONS, and
"Proxy summary and notice" before the first one found. What was found is returned with the
labels, so a filing whose headings could not be read is reported, not silently mislabelled.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

_ZERO_WIDTH = re.compile("[​‌‍﻿]")

# (item, label, how its title starts)
ITEMS_10K: List[Tuple[str, str, str]] = [
    ("1", "Item 1 Business", r"business"),
    ("1A", "Item 1A Risk Factors", r"risk\s+factors"),
    ("1B", "Item 1B Unresolved Staff Comments", r"unresolved"),
    ("1C", "Item 1C Cybersecurity", r"cybersecurity"),
    ("2", "Item 2 Properties", r"properties"),
    ("3", "Item 3 Legal Proceedings", r"legal\s+proceedings"),
    ("4", "Item 4 Mine Safety Disclosures", r"mine\s+safety"),
    ("5", "Item 5 Market for Common Equity", r"market\s+for"),
    ("6", "Item 6 Reserved", r"(?:\[?\s*reserved|selected)"),
    ("7", "Item 7 MD&A", r"management\W{0,3}s?\s+discussion"),
    ("7A", "Item 7A Quantitative Disclosures", r"quantitative\s+and\s+qualitative"),
    ("8", "Item 8 Financial Statements", r"(?:consolidated\s+)?financial\s+statements"),
    ("9", "Item 9 Changes in Accountants", r"changes\s+in\s+and\s+disagreements"),
    ("9A", "Item 9A Controls and Procedures", r"controls\s+and\s+procedures"),
    ("9B", "Item 9B Other Information", r"other\s+information"),
    ("9C", "Item 9C Foreign Jurisdictions", r"disclosure\s+regarding"),
    ("10", "Item 10 Directors Officers", r"directors"),
    ("11", "Item 11 Executive Compensation", r"executive\s+compensation"),
    ("12", "Item 12 Security Ownership", r"security\s+ownership"),
    ("13", "Item 13 Certain Relationships", r"certain\s+relationships"),
    ("14", "Item 14 Accountant Fees", r"principal\s+account"),
    ("15", "Item 15 Exhibits", r"exhibit"),
    ("16", "Item 16 Form 10-K Summary", r"form\s+10-?k\s+summary"),
]
COVER = "Cover and contents"
ITEM_8, ITEM_15 = "Item 8 Financial Statements", "Item 15 Exhibits"
GROUPS = {"Item 1 Business": "Item 1", "Item 1A Risk Factors": "Item 1A", "Item 7 MD&A": "Item 7", ITEM_8: "Item 8"}
_ITEM_ORDER = {item: i for i, (item, _, _) in enumerate(ITEMS_10K)}
_ITEM_LABEL = {item: label for item, label, _ in ITEMS_10K}
_ITEM_TITLE = {item: re.compile(title, re.IGNORECASE) for item, _, title in ITEMS_10K}
# The same titles with the spaces optional, for a title the HTML splits across text nodes
# (small capitals: "B" / "USINESS"; "Management" / "’" / "s Discussion")
_ITEM_TITLE_GLUED = {item: re.compile(title.replace(r"\s+", r"\s*"), re.IGNORECASE) for item, _, title in ITEMS_10K}
# A heading line: "Item 1A. Risk Factors", "PART I ITEM 1. BUSINESS", or "Item 1A." with the title on the next line
_ITEM_LINE = re.compile(r"^(?:part\s+[ivx]+\W{0,6})?item\s*(\d{1,2}[abc]?)\b\s*[.:\-–—|]*\s*(.*)$", re.IGNORECASE)
# "see Item 1A, Risk Factors", "in Part I, Item 1A" — the end of a sentence that refers to an item
_REFERENCE_BEFORE = re.compile(
    r"(?:\bsee|\bin|\bunder|\bto|\bof|\band|\bwith|\bwithin|\bcaption(?:ed)?|\bentitled|\bheading|\bsection|\bthis|"
    r"\bour|\bthe|,|[“\"'(‘])\s*[“\"'(‘]*\s*(?:part\s+[iv]+\s*,?\s*[–—-]?\s*)?[“\"'(‘]*\s*$", re.IGNORECASE)
_PART_BEFORE = re.compile(r"part\s+[ivx]+\W{0,8}$", re.IGNORECASE)
INDEX_GAP, INDEX_MIN_ITEMS = 700, 8            # a table of contents: many item headings, close together, in order
# Financial statements printed after the last item (the "F-pages"), which Item 8 only points to
_STATEMENTS_APPENDIX = re.compile(
    r"index\s+to\s+(?:the\s+)?consolidated\s+financial\s+statements|"
    r"report\s+of\s+independent\s+registered\s+public\s+accounting\s+firm|"
    r"consolidated\s+statements?\s+of\s+(?:income|operations|earnings)", re.IGNORECASE)
_AFTER_STATEMENTS = re.compile(r"^(?:exhibit\s+index|index\s+to\s+exhibits|signatures?)\W*$", re.IGNORECASE)
POINTER_ONLY = 3000                              # an Item 8 this short only points to the statements
STATEMENTS_MIN = 20_000                          # the statements and their notes run far longer than this

# A 10-K without item headings (Intel's): its sections carry plain titles, repeated with the page
# number at the foot of every page. (label, the whole line)
RUNNING_TITLES: List[Tuple[str, str]] = [
    ("Item 1 Business", r"(?:our\s+)?business|fundamentals\s+of\s+our\s+business|a\s+year\s+in\s+review|"
                        r"our\s+(?:strategy|capital|products|people)"),
    ("Item 1A Risk Factors", r"risk\s+factors(?:\s+and\s+other\s+key\s+information)?"),
    ("Item 7 MD&A", r"md&a|management\W{0,3}s\s+discussion\s+and\s+analysis(?:\s+of\s+financial\s+condition\s+and\s+results\s+of\s+operations)?(?:\s*\(md&a\))?"),
    (ITEM_8, r"(?:consolidated\s+)?financial\s+statements(?:\s+and\s+(?:supplemental\s+details|supplementary\s+data))?|"
             r"notes\s+to\s+(?:the\s+)?consolidated\s+financial\s+statements|auditor\W{0,2}s\s+reports?"),
    ("Other sections", r"supplemental\s+details|other\s+key\s+information|form\s+10-k\s+cross-reference\s+index|"
                       r"exhibits?(?:\s+index)?|signatures|controls\s+and\s+procedures|properties|"
                       r"corporate\s+governance|key\s+terms|quantitative\s+and\s+qualitative\s+disclosures\s+about\s+market\s+risk"),
]
_RUNNING_LINES = [(label, re.compile(rf"^(?:{pattern})$", re.IGNORECASE)) for label, pattern in RUNNING_TITLES]
OTHER_SECTIONS = "Other sections"
RUNNING_ISLAND = 8000                           # about one page of text

# Proxy statements: (label, how a heading line for it starts)
PROXY_SECTIONS: List[Tuple[str, str]] = [
    ("Election of Directors", r"election\s+of\s+(?:our\s+)?directors|(?:our\s+)?director\s+nominees|"
                              r"nominees\s+for\s+(?:election|director)|board\s+of\s+directors\s+nominees|"
                              r"(?:\d{4}\s+)?nominees?\s+for\s+director|director\s+biograph|continuing\s+directors|"
                              r"our\s+(?:director\s+)?nominees|"
                              r"information\s+(?:about|regarding|concerning)\s+(?:our\s+)?(?:directors|nominees)"),
    ("Corporate Governance", r"corporate\s+governance|board\s+leadership|director\s+independence|"
                             r"board\s+committees|committees\s+of\s+(?:the|our)\s+board|board\s+and\s+committee|"
                             r"certain\s+relationships\s+and\s+related|related[- ](?:person|party)\s+transactions"),
    ("Director Compensation", r"(?:non-employee\s+)?director\s+compensation|compensation\s+of\s+(?:non-employee\s+)?directors"),
    ("Executive Officers", r"(?:our\s+)?executive\s+officers|information\s+(?:about|regarding|concerning)\s+(?:our\s+)?executive\s+officers"),
    ("Compensation Discussion and Analysis", r"compensation\s+discussion\s+(?:and|&)\s+analysis|"
                                             r"(?:hr\s+and\s+|human\s+resources\s+and\s+)?compensation\s+committee\s+report|"
                                             r"report\s+of\s+the\s+(?:\w+\s+){0,4}compensation\s+committee|"
                                             r"executive\s+compensation(?:\s+(?:overview|program|matters))?\W*$|"
                                             r"compensation\s+of\s+(?:our\s+)?(?:named\s+)?executive\s+officers"),
    ("Executive Compensation Tables", r"summary\s+compensation\s+table|grants\s+of\s+plan-based\s+awards|"
                                      r"outstanding\s+equity\s+awards|executive\s+compensation\s+tables|"
                                      r"potential\s+payments\s+upon|option\s+exercises\s+and\s+stock\s+vested|"
                                      r"equity\s+compensation\s+plan\s+information"),
    ("Pay Versus Performance", r"pay\s+versus\s+performance|(?:ceo\s+)?pay\s+ratio"),
    ("Audit Matters", r"audit\s+committee\s+report|report\s+of\s+the\s+audit\s+committee|"
                      r"ratification\s+of|audit\s+(?:and\s+related\s+)?fees|principal\s+accountant\s+fees|"
                      r"fees\s+(?:paid|billed)\s+to"),
    ("Security Ownership", r"security\s+ownership|beneficial\s+ownership|stock\s+ownership\s+of|"
                           r"ownership\s+of\s+(?:our\s+)?(?:common\s+)?(?:stock|securities)|delinquent\s+section\s+16"),
    ("Stockholder Proposals", r"(?:stockholder|shareholder)\s+proposals?"),
    ("Meeting Information", r"questions\s+and\s+answers|(?:general\s+)?information\s+(?:about|regarding|concerning)\s+the\s+(?:annual\s+)?meeting|"
                            r"voting\s+(?:procedures|information|instructions|matters)|how\s+(?:do\s+i|to)\s+vote|"
                            r"about\s+the\s+(?:annual\s+)?meeting|other\s+(?:matters|business)|householding|"
                            r"additional\s+information"),
    # a numbered proposal that is none of the above (say-on-pay, a plan approval, a charter amendment)
    ("Other Proposals", r"(?<=.)|(?!)"),
    ("Appendix", r"(?!)"),
]
PROXY_START = "Proxy summary and notice"
_PROPOSAL_PREFIX = r"(?:proposal\s*(?:no\.?\s*)?(?:\d+|one|two|three|four|five|six)\s*[:.\-–—]*\s*)?(?:advisory\s+vote\s+(?:on|to\s+approve)\s+)?"
_PROXY_LINES = [(label, re.compile(rf"^{_PROPOSAL_PREFIX}(?:{pattern})", re.IGNORECASE))
                for label, pattern in PROXY_SECTIONS if label not in ("Other Proposals", "Appendix")]
_PROXY_LINES += [
    ("Other Proposals", re.compile(r"^proposal\s*(?:no\.?\s*)?(?:\d+|one|two|three|four|five|six|seven)\b", re.IGNORECASE)),
    ("Appendix", re.compile(r"^(?:appendix|annex)\s+[a-z0-9]{1,3}\b", re.IGNORECASE)),
]
PROXY_HEADING_MAX = 110                         # a heading is a short line
PROXY_INDEX_GAP, PROXY_INDEX_MIN = 300, 5       # a contents list: several headings in quick succession


def clean(text: str) -> str:
    return " ".join(_ZERO_WIDTH.sub("", text).replace(" ", " ").split())


# ── the filing's text in reading order ────────────────────────────────────────

def reading_order(pages: List[Any]) -> Tuple[str, List[Tuple[int, str]], List[Tuple[int, int, str]]]:
    """The filing's running text, its lines and its pages.

    pages: the loader's pages in order (each with .text and .section — the old label, which the
    chunker grouped pages by). Returns (text, [(position, line)], [(start, end, old label)]).
    The loader cut the text into pages at fixed lengths, so the pages are joined back before
    the text is split into its original lines (one per HTML text node).
    """
    raw = "".join(_text(p) for p in pages)
    lines: List[Tuple[int, str]] = []
    parts: List[str] = []
    position = 0
    raw_to_clean: List[Tuple[int, int]] = []        # (raw offset, clean offset) at each line start
    raw_position = 0
    for raw_line in raw.split("\n"):
        line = clean(raw_line)
        raw_to_clean.append((raw_position, position))
        raw_position += len(raw_line) + 1
        if not line:
            continue
        lines.append((position, line))
        parts.append(line)
        position += len(line) + 1
    text = " ".join(parts)

    def to_clean(offset: int) -> int:
        at = 0
        for raw_at, clean_at in raw_to_clean:
            if raw_at > offset:
                break
            at = clean_at
        return at

    spans: List[Tuple[int, int, str]] = []
    raw_position = 0
    for page in pages:
        start = to_clean(raw_position)
        raw_position += len(_text(page))
        spans.append((start, to_clean(raw_position), _old_label(page)))
    if spans:
        spans[-1] = (spans[-1][0], len(text), spans[-1][2])
    return text, lines, spans


def _text(page: Any) -> str:
    return page["text"] if isinstance(page, dict) else page.text


def _old_label(page: Any) -> str:
    return (page.get("section") if isinstance(page, dict) else page.section) or "Unknown"


# ── 10-K: item headings ───────────────────────────────────────────────────────

def _index_regions(matches: List[Tuple[int, str]]) -> List[Tuple[int, int]]:
    """Stretches where many item headings follow one another closely and in order: a table of
    contents or a cross-reference index. The run ends where the item numbers start again
    ("… Item 16 … PART I Item 1. Business" is the body beginning right after the contents)."""
    regions: List[Tuple[int, int]] = []
    i = 0
    while i < len(matches):
        j = i
        while (j + 1 < len(matches) and matches[j + 1][0] - matches[j][0] <= INDEX_GAP
               and _ITEM_ORDER[matches[j + 1][1]] > _ITEM_ORDER[matches[j][1]]):
            j += 1
        if j - i + 1 >= INDEX_MIN_ITEMS:
            regions.append((matches[i][0], matches[j][0]))
            i = j + 1
        else:
            i += 1
    return regions


def _item_headings(text: str, lines: List[Tuple[int, str]]) -> List[Tuple[int, str, int]]:
    """(position, item, heading score) for every line that starts an item heading."""
    found: List[Tuple[int, str, int]] = []
    for i, (position, line) in enumerate(lines):
        match = _ITEM_LINE.match(line)
        if not match:
            continue
        item = match.group(1).upper()
        if item not in _ITEM_TITLE:
            continue
        # the title follows on the same line, or on the next one or two ("Item 1A." / "Risk Factors"),
        # or in pieces over the next few
        rest = " ".join([match.group(2)] + [l for _, l in lines[i + 1:i + 3]]).strip()
        glued = "".join([match.group(2)] + [l for _, l in lines[i + 1:i + 7]]).strip()
        if not _ITEM_TITLE[item].match(rest) and not _ITEM_TITLE_GLUED[item].match(glued):
            continue
        before = text[max(0, position - 45):position]
        if _REFERENCE_BEFORE.search(before):
            continue
        score = 1 + 2 * line.lstrip()[:4].isupper() + 2 * bool(_PART_BEFORE.search(before) or line[:4].lower() == "part")
        found.append((position, item, score))
    return found


def find_10k_sections(text: str, lines: List[Tuple[int, str]]) -> List[Tuple[int, str]]:
    """(start position, label) of each item found, in reading order.

    Headings inside a table of contents or cross-reference index, and references inside a
    sentence, are set aside. From what remains, the longest run of items in their filing order
    is taken — one stray early mention of a late item cannot push the real headings out —
    preferring lines that look like headings. Financial statements printed after the last item
    are labelled Item 8, up to the exhibit index or the signatures.
    """
    headings = _item_headings(text, lines)
    regions = _index_regions([(pos, item) for pos, item, _ in headings])
    candidates = [h for h in headings if not any(a <= h[0] <= b for a, b in regions)]
    best: List[Tuple[int, int]] = []             # per candidate: (chain value, previous index)
    for i, (pos, item, score) in enumerate(candidates):
        value, previous = 0, -1
        for j in range(i):
            if _ITEM_ORDER[candidates[j][1]] < _ITEM_ORDER[item] and best[j][0] > value:
                value, previous = best[j][0], j
        best.append((value + 100 + score, previous))
    chosen: List[Tuple[int, str]] = []
    if best:
        i = max(range(len(best)), key=lambda k: best[k][0])
        while i != -1:
            chosen.append((candidates[i][0], _ITEM_LABEL[candidates[i][1]]))
            i = best[i][1]
        chosen.sort()
    key_items = sum(1 for _, label in chosen if label in GROUPS)
    if key_items < 3:
        running = find_running_title_sections(lines)
        if sum(1 for label in {l for _, l in running} if label in GROUPS) > key_items:
            return running
    if not chosen:
        return chosen

    # Statements printed after the items: Item 8 when the item itself is missing or only a pointer
    bounds = chosen + [(len(text), "")]
    item_8 = [bounds[k + 1][0] - pos for k, (pos, label) in enumerate(chosen) if label == ITEM_8]
    if not item_8 or item_8[0] < POINTER_ONLY:
        after = next((pos for pos, label in chosen if label == ITEM_15), chosen[-1][0])
        for appendix in _STATEMENTS_APPENDIX.finditer(text, after):
            following = [pos for pos, _ in chosen if pos > appendix.start()]
            end = following[0] if following else len(text)
            if end - appendix.start() <= STATEMENTS_MIN:
                continue                         # a mention in the list of statements, not the statements
            chosen.append((appendix.start(), ITEM_8))
            closing = next((pos for pos, line in lines
                            if appendix.start() + STATEMENTS_MIN < pos < end and _AFTER_STATEMENTS.match(line)), None)
            if closing is not None:
                chosen.append((closing, ITEM_15))
            break
    return sorted(chosen)


def find_running_title_sections(lines: List[Tuple[int, str]]) -> List[Tuple[int, str]]:
    """Sections of a 10-K that names its parts by title only, from its page footers.

    A title directly followed (or preceded) by a page number is a page footer: it labels the
    page that ends there, so that page's text — back to the previous footer — takes its label.
    A title standing alone is not used (it is as often a link to the section as its heading).
    A cluster of titles with page numbers is the contents page.
    """
    markers: List[Tuple[int, str, bool]] = []
    for i, (position, line) in enumerate(lines):
        if len(line) > 90:
            continue
        for label, pattern in _RUNNING_LINES:
            if pattern.match(line):
                neighbours = [lines[k][1] for k in (i - 1, i + 1) if 0 <= k < len(lines)]
                if any(n.isdigit() for n in neighbours):
                    markers.append((position, label, True))
                break
    keep = [True] * len(markers)
    i = 0
    while i < len(markers):
        j = i
        while j + 1 < len(markers) and markers[j + 1][0] - markers[j][0] <= PROXY_INDEX_GAP:
            j += 1
        if j - i + 1 >= PROXY_INDEX_MIN:
            for k in range(i, j + 1):
                keep[k] = False
        i = j + 1
    sections: List[Tuple[int, str]] = []
    previous = next((markers[k][0] for k in range(len(markers) - 1, -1, -1) if not keep[k]), 0)
    first = True
    for (position, label, footer), kept in zip(markers, keep):
        if not kept:
            if first:
                previous = position              # the body starts after the contents page
            continue
        first = False
        start = previous if footer else position
        if not sections or sections[-1][1] != label:
            sections.append((start, label))
        previous = position
    # A single page footed differently in the middle of a section (a stray footer) is not a section
    smoothed: List[Tuple[int, str]] = []
    for k, (start, label) in enumerate(sections):
        end = sections[k + 1][0] if k + 1 < len(sections) else None
        island = (end is not None and end - start < RUNNING_ISLAND and smoothed
                  and smoothed[-1][1] == sections[k + 1][1])
        if not island and (not smoothed or smoothed[-1][1] != label):
            smoothed.append((start, label))
    return smoothed


# ── proxy statements: section titles ──────────────────────────────────────────

def find_proxy_sections(text: str, lines: List[Tuple[int, str]]) -> List[Tuple[int, str]]:
    """(start position, label) of each stretch of a proxy statement.

    A heading is a short line that starts with one of the section titles ("Proposal 1: Election
    of Directors", "COMPENSATION DISCUSSION AND ANALYSIS", "Security Ownership of …"). Several
    headings in quick succession are a contents list and are set aside. A section runs until
    the next heading of a different section.
    """
    headings: List[Tuple[int, str]] = []
    for position, line in lines:
        if len(line) > PROXY_HEADING_MAX:
            continue
        for label, pattern in _PROXY_LINES:
            if pattern.match(line):
                headings.append((position, label))
                break
    # contents lists: runs of headings close together
    keep = [True] * len(headings)
    i = 0
    while i < len(headings):
        j = i
        while j + 1 < len(headings) and headings[j + 1][0] - headings[j][0] <= PROXY_INDEX_GAP:
            j += 1
        if j - i + 1 >= PROXY_INDEX_MIN:
            for k in range(i, j + 1):
                keep[k] = False
        i = j + 1
    sections: List[Tuple[int, str]] = []
    for (position, label), kept in zip(headings, keep):
        if kept and (not sections or sections[-1][1] != label):
            sections.append((position, label))
    return sections


# ── labelling the chunks ──────────────────────────────────────────────────────

def _label_at(position: int, sections: List[Tuple[int, str]], default: str) -> str:
    label = default
    for start, name in sections:
        if start > position:
            break
        label = name
    return label


def locate(chunk_text: str, text: str, spans: List[Tuple[int, int]]) -> Optional[int]:
    """Where a chunk's middle lies in the running text (None if it cannot be found).

    A chunk was cut from the pages that shared its old label, joined together, so it may run
    across pages that are far apart; a short passage from its middle is looked up instead of
    the whole chunk, first within those pages, then anywhere.
    """
    body = clean(chunk_text)
    if not body:
        return None
    for fraction in (0.5, 0.35, 0.65, 0.2, 0.8):
        at = int(len(body) * fraction)
        start = body.find(" ", max(0, at - 30))
        probe = body[start + 1:start + 61] if start != -1 else body[:60]
        if len(probe) < 25:
            probe = body[:60]
        for lo, hi in spans + [(0, len(text))]:
            found = text.find(probe, lo, hi + len(probe))
            if found != -1:
                return found
    return None


def label_filing(chunks: List[Dict[str, Any]], pages: List[Any], filing_type: str) -> Dict[str, Any]:
    """Section label for every chunk of one filing.

    Returns {"labels": {chunk_id: label}, "sections": [(start, label)], "found": [labels],
    "length": characters of running text, "unplaced": [chunk ids not found in the text]}.
    A chunk that cannot be found takes the label of the chunk before it.
    """
    text, lines, page_spans = reading_order(pages)
    is_proxy = filing_type.upper().startswith("DEF")
    sections = find_proxy_sections(text, lines) if is_proxy else find_10k_sections(text, lines)
    default = PROXY_START if is_proxy else COVER
    by_old_label: Dict[str, List[Tuple[int, int]]] = {}
    for start, end, old in page_spans:
        by_old_label.setdefault(old, []).append((start, end))
    labels: Dict[str, str] = {}
    unplaced: List[str] = []
    previous = default
    for chunk in chunks:
        position = locate(chunk.get("text", ""), text, by_old_label.get(chunk.get("section") or "Unknown", []))
        if position is None:
            unplaced.append(chunk["chunk_id"])
            labels[chunk["chunk_id"]] = previous
            continue
        previous = labels[chunk["chunk_id"]] = _label_at(position, sections, default)
    return {"labels": labels, "sections": sections, "found": [label for _, label in sections],
            "length": len(text), "unplaced": unplaced}


# Proxy sections by what they are about. Neighbouring sections of one group are often told apart
# only by a sub-heading, so the group is the more dependable label.
PROXY_GROUPS = {
    "Election of Directors": "Board and governance", "Corporate Governance": "Board and governance",
    "Director Compensation": "Compensation", "Executive Officers": "Compensation",
    "Compensation Discussion and Analysis": "Compensation", "Executive Compensation Tables": "Compensation",
    "Pay Versus Performance": "Compensation",
    "Audit Matters": "Audit", "Security Ownership": "Ownership",
    "Stockholder Proposals": "Proposals and meeting", "Other Proposals": "Proposals and meeting",
    "Meeting Information": "Proposals and meeting", PROXY_START: "Proposals and meeting",
    "Appendix": "Appendix",
}


def section_group(label: str) -> str:
    """The coarser label retrieval scopes by: Item 1, Item 1A, Item 7, Item 8 or Other for a 10-K;
    one of PROXY_GROUPS' values for a proxy statement."""
    if label in PROXY_GROUPS:
        return PROXY_GROUPS[label]
    return GROUPS.get(label, "Other")

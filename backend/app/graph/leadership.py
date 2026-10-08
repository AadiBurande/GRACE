"""
Leadership extraction — who is CEO, an executive, or a director, per filing.

Replaces the generic entity extractor for leadership facts. The generic pass
labelled people loosely (e.g. Intel's interim co-CEO recorded as a board
member); this pass:

  1. selects only the chunks that talk about leadership (keyword cues),
     so a filing costs ~6-18 LLM calls instead of ~70-100;
  2. asks a narrow question with a closed role vocabulary;
  3. aggregates the chunk answers into one snapshot per filing, which the
     temporal upsert (temporal.py) turns into versioned graph edges.

Per-chunk answers are cached in data/chunks/<doc>/leadership_cache.json,
so an interrupted build resumes where it stopped.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from app.graph.board_roster import OFFICER_TABLE
from app.graph.entity_resolution import clean_person_name, is_full_name, person_key, resolve_surnames
from app.ingestion.entity_extractor import is_informative_chunk
from app.llm.provider import get_llm_provider
from app.utils.logging import get_logger

logger = get_logger(__name__)

Role = Literal["ceo", "interim_ceo", "executive", "director", "chair"]

LEADERSHIP_CUES = (
    "Chief Executive Officer",
    "director nominee",
    "Director Nominee",
    "Director since",
    "Executive Officers",
    "executive officers",
    "Board of Directors",
    "has served as",
    "Chair of the Board",
    "Chairman",
)
# Chunks per filing: 10-Ks name leadership in one short section; proxies
# spread director biographies over many chunks.
MAX_CHUNKS = {"10-K": 6, "DEF-14A": 18}
MIN_CUE_SCORE = {"10-K": 1, "DEF-14A": 2}
CHUNK_CHAR_LIMIT = 7000
CACHE_FILENAME = "leadership_cache.json"


class PersonRole(BaseModel):
    name: str = Field(..., description="Full name as written, e.g. 'Lip-Bu Tan'")
    # Free strings: the model sometimes invents a role ("corporate_secretary"), and a
    # strict Literal would reject the whole chunk. Unknown roles are dropped in grounding.
    roles: List[str] = Field(default_factory=list)
    title: str = Field(default="", description="Title as written, e.g. 'Chief Financial Officer'")


class LeadershipFacts(BaseModel):
    people: List[PersonRole] = Field(default_factory=list)


_SYSTEM = (
    "You extract company leadership from SEC filings. Report only what the text states. "
    "Respond with valid JSON only."
)


def build_prompt(company: str, filing_type: str, text: str) -> str:
    return f"""Company: {company}
Filing: {filing_type}

Text:
---
{text[:CHUNK_CHAR_LIMIT]}
---

List the people this text says CURRENTLY hold a leadership role at {company}.
Roles (use only these):
- "ceo": the current Chief Executive Officer of {company}
- "interim_ceo": an interim, acting or co-Chief Executive Officer of {company}
- "executive": another current executive officer of {company} (CFO, COO, President, EVP, SVP, General Counsel, ...)
- "director": a current member of {company}'s Board of Directors, including director nominees
- "chair": the Chair or Chairman of {company}'s Board

Rules:
- Skip people described as former, retired, departed or deceased, and roles they held in the past.
- A director's roles at OTHER companies (e.g. "also serves on the board of X") are not roles at {company}.
- Skip anyone whose role at {company} the text does not state. Use full names as written.
- If the text names no current leaders of {company}, return an empty list.

Return JSON: {{"people": [{{"name": "<full name>", "roles": ["<role>"], "title": "<title as written>"}}]}}"""


def cue_score(text: str) -> int:
    return sum(text.count(cue) for cue in LEADERSHIP_CUES)


def select_chunks(chunks: List[Dict[str, Any]], filing_type: str) -> List[Dict[str, Any]]:
    """The parent chunks most likely to name leaders, highest cue score first."""
    min_score = MIN_CUE_SCORE.get(filing_type, 1)
    cap = MAX_CHUNKS.get(filing_type, 8)
    candidates = [
        (cue_score(c["text"]), i, c)
        for i, c in enumerate(chunks)
        if c.get("is_parent") and is_informative_chunk(c.get("text", ""))
    ]
    candidates = [t for t in candidates if t[0] >= min_score]
    candidates.sort(key=lambda t: (-t[0], t[1]))
    return [c for _, _, c in candidates[:cap]]


# ── Grounding: keep only what the chunk text supports ────────────────────────
# The local model invents plausible names when its output runs long (a real
# run produced a loop of "Rajesh Nair / Rajiv Suri" from an exhibit list that
# names neither). Every person must be findable in the chunk, and every role
# needs role words near one of their mentions.

_ROLE_CUES: Dict[str, tuple] = {
    "ceo": ("chief executive officer", "ceo"),
    "interim_ceo": ("chief executive officer", "ceo"),
    "executive": ("officer", "president", "general counsel", "vice president", "chief", "executive"),
    "director": ("director", "board", "nominee"),
    "chair": ("chair",),
}
# Words that mark a past role right next to the name ("Retirement and
# Separation Agreement between Intel and Patrick Gelsinger")
_PAST_CUES = ("retire", "separation", "former", "resign", "departure", "passed away", "emeritus")
_WINDOW = 250


def _mention_windows(text_lower: str, person: str) -> List[str]:
    """Text around each mention of the person's surname."""
    parts = clean_person_name(person).lower().split()
    if not parts:
        return []
    last = parts[-1]
    windows, start = [], 0
    while True:
        i = text_lower.find(last, start)
        if i == -1:
            return windows
        windows.append(text_lower[max(0, i - _WINDOW): i + len(last) + _WINDOW])
        start = i + len(last)


def ground_people(people: List[Dict[str, Any]], text: str) -> List[Dict[str, Any]]:
    """Drop people not named in the text and roles the text doesn't support near them."""
    # "By Order of the Board of Directors, Timothy S. Teter, Secretary" is a signature
    # line, not a directorship — blank it (same length, so positions stay valid)
    text_lower = re.sub(
        r"by order of the board(?: of directors)?",
        lambda m: " " * len(m.group(0)),
        text.lower(),
    )
    grounded: List[Dict[str, Any]] = []
    seen: set = set()
    for p in people:
        name = clean_person_name(p.get("name", ""))
        parts = name.lower().split()
        if len(parts) < 2 or parts[0] not in text_lower or parts[-1] not in text_lower:
            continue
        # A name in the exhibit index ("Offer Letter … between the Company and Philip Carter, filed as
        # Exhibit 10.1 …") says an agreement exists, not that the person holds a role today
        in_exhibit_list = re.compile(
            r"(?:letter|agreement)\b[^|]{0,200}?" + re.escape(parts[-1])
            + r"[^|]{0,160}?(?:filed as exhibit|incorporated (?:herein )?by reference|\b10-[kq]\b|\b8-k\b)")
        windows = [w for w in _mention_windows(text_lower, name) if not in_exhibit_list.search(w)]
        roles = []
        for role in p.get("roles") or []:
            role = str(role).strip().lower()
            if role not in _ROLE_CUES:
                continue
            cues = _ROLE_CUES[role]
            supporting = [w for w in windows if any(c in w for c in cues)]
            if not supporting:
                continue
            if role in ("ceo", "interim_ceo") and all(any(c in w for c in _PAST_CUES) for w in supporting):
                continue
            roles.append(role)
        # An "Interim Co-Chief Executive Officer" title makes an interim CEO even if the
        # model only tagged "executive" — but only when the text near THIS person says so
        # (the model once copied a co-CEO's title onto a colleague).
        title = (p.get("title") or "").lower()
        if (
            "chief executive officer" in title
            and any(w in title for w in ("interim", "co-chief", "acting"))
            and any(("interim" in w or "co-chief" in w) and "chief executive" in w for w in windows)
            and "interim_ceo" not in roles
        ):
            roles.append("interim_ceo")
        key = person_key(name)
        if roles and key not in seen:
            seen.add(key)
            grounded.append({"name": name, "roles": roles, "title": p.get("title", "")})
    return grounded


# ── Per-filing extraction (cached) ────────────────────────────────────────────

def _load_cache(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


async def extract_filing(
    chunks_dir: Path,
    company: str,
    filing_type: str,
    force: bool = False,
    llm: Any = None,
    progress: Optional[Callable[[int, int, bool], None]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Grounded leadership facts for each selected chunk of one filing: {chunk_id: [person dicts]}.

    The cache stores the model's raw answers (reused unless force=True, saved
    after every chunk so an interrupted run loses at most one LLM call);
    grounding is applied on the way out, so improving it needs no re-extraction.
    """
    chunks = json.loads((chunks_dir / "chunks.json").read_text(encoding="utf-8"))
    selected = select_chunks(chunks, filing_type)
    cache_path = chunks_dir / CACHE_FILENAME
    cache = {} if force else _load_cache(cache_path)
    llm = llm or get_llm_provider()

    results: Dict[str, List[Dict[str, Any]]] = {}
    for n, chunk in enumerate(selected, 1):
        cid = chunk["chunk_id"]
        if cid in cache:
            results[cid] = ground_people(cache[cid], chunk["text"])
            if progress:
                progress(n, len(selected), True)
            continue
        try:
            facts = await llm.generate_structured(
                prompt=build_prompt(company, filing_type, chunk["text"]),
                output_model=LeadershipFacts,
                system_prompt=_SYSTEM,
                temperature=0.0,
                max_tokens=700,
            )
            people = [p.model_dump() for p in facts.people]
        except Exception as e:
            # Keep going; the chunk contributes nothing now and is NOT cached, so a rerun retries it
            logger.warning("leadership_chunk_failed", chunk_id=cid, error=str(e))
            results[cid] = []
            if progress:
                progress(n, len(selected), False)
            continue
        cache[cid] = people
        results[cid] = ground_people(people, chunk["text"])
        cache_path.write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")
        if progress:
            progress(n, len(selected), False)
    return results


# ── Snapshot aggregation ──────────────────────────────────────────────────────

@dataclass
class FilingSnapshot:
    """Leadership as one filing reports it (names are display names)."""
    document_id: str
    ticker: str
    filing_type: str
    filing_date: str
    ceo: List[str] = field(default_factory=list)
    interim_ceo: bool = False
    executives: List[str] = field(default_factory=list)
    directors: List[str] = field(default_factory=list)
    titles: Dict[str, str] = field(default_factory=dict)
    # Earlier executives the extraction missed but the filing text still names next
    # to an officer title (e.g. on the signature page): not a departure
    executives_still_named: List[str] = field(default_factory=list)
    # Roster check (board_roster.py). None on snapshots built before it existed.
    # stated_directors: the number of directors the proxy itself states; directors_complete:
    # exactly that many were found, so a missing name is a departure
    stated_directors: Optional[int] = None
    directors_complete: Optional[bool] = None
    # directors the proxy names but says are leaving (not standing for re-election): not in `directors`
    directors_not_standing: List[str] = field(default_factory=list)
    # executives_complete: the executives are the filing's own executive-officer table and it includes
    # the finance chief, so a missing name is a departure; False when they are not (general prompt
    # only, a table without the finance chief, or a proxy's list of named executive officers)
    executives_complete: Optional[bool] = None
    # executives taken from a proxy's officer table or list (the 10-K gives none)
    executives_from_proxy: bool = False

    @property
    def is_proxy(self) -> bool:
        return self.filing_type.upper().startswith("DEF")


def merge_snapshots(stored: List[Dict[str, Any]], new: List[FilingSnapshot]) -> Tuple[List[FilingSnapshot], List[FilingSnapshot]]:
    """Combine the stored snapshots with a partial build's new ones (incremental build, --docs).

    Returns (all snapshots, the snapshots to replay). A new snapshot replaces the stored one of
    the same filing. The replay set is every snapshot — stored and new — of the companies the
    build touched, so adding one filing extends its company's history without rewriting it
    from that filing alone; other companies are left as they are in the graph.
    """
    fresh = {s.document_id for s in new}
    kept = [FilingSnapshot(**d) for d in stored if d["document_id"] not in fresh]
    everything = sorted(kept + list(new), key=lambda s: (s.ticker, s.filing_date, s.document_id))
    touched = {s.ticker for s in new}
    return everything, [s for s in everything if s.ticker in touched]


_FORMER_MARKERS = ("former", "retired", "departed", "previously", "emeritus")
_FINANCE_CHIEF = re.compile(r"chief financial officer|principal financial officer|\bcfo\b", re.IGNORECASE)
_OFFICER_TITLE_RE = re.compile(
    r"chief [a-z]+ officer|vice president|\bpresident\b|treasurer|controller|general counsel|\bofficer\b",
    re.IGNORECASE,
)
_DEPARTURE_RE = re.compile(
    r"\b(former|formerly|retired|retire|resigned|resignation|departed|departure|stepped down|until|separation)\b",
    re.IGNORECASE,
)


def officers_named_in_text(names: Iterable[str], text: str, window: int = 160) -> List[str]:
    """The names the text still states next to an officer title, with no departure cue nearby.

    Guards the replay against extraction misses: a 10-K signed "/s/ Jean Hu, Executive
    Vice President, Chief Financial Officer" still has Jean Hu as CFO even when the
    model's reading of the executive-officer section left her out.
    """
    found: List[str] = []
    for name in names:
        tokens = [t for t in re.findall(r"[A-Za-z][A-Za-z'-]+", name) if len(t) > 1]
        if len(tokens) < 2:
            continue
        pattern = re.compile(rf"\b{re.escape(tokens[0])}\b[\w.\s-]{{0,20}}?\b{re.escape(tokens[-1])}\b")
        for m in pattern.finditer(text):
            near = text[m.end():m.end() + window]
            around = text[max(0, m.start() - window):m.end() + window]
            if _OFFICER_TITLE_RE.search(near) and not _DEPARTURE_RE.search(around):
                found.append(name)
                break
    return found


# "Chief Executive Officer, Coherent Corp." / "CEO of Coherent" — the organisation the title belongs to
_ROLE_WORDS = (
    "president", "officer", "chair", "director", "general manager", "general counsel",
    "vice", "head of", "cfo", "coo", "cto", "secretary", "treasurer",
)
# Staff officers named in a proxy (general counsel signing the notice, the CFO in
# compensation tables) are not directors unless their title says so
_STAFF_OFFICER_RE = re.compile(
    r"general counsel|\bsecretary\b|chief (?:financial|accounting|legal) officer|controller|treasurer",
    re.IGNORECASE,
)
_BOARD_TITLE_RE = re.compile(r"director|chair|board|chief executive|\bceo\b|(?<!vice )president", re.IGNORECASE)
_TITLE_ORG_RE = re.compile(r"(?:chief executive officer|\bceo\b)\s*(?:,|of|at)\s+(.+)$", re.IGNORECASE)


def _title_is_elsewhere(title: str, company_aliases: Iterable[str]) -> bool:
    """True when a CEO title names an organisation other than the filing company.

    Proxy director biographies lead with a director's day job ("James R. Anderson —
    Chief Executive Officer, Coherent Corp."); that is not a CEO role at the filer.
    "Chief Executive Officer of Intel Products" stays with Intel.
    """
    m = _TITLE_ORG_RE.search(title or "")
    if not m:
        return False
    org = m.group(1).lower()
    # "Interim Co-CEO, Executive Vice President and CFO" continues with more roles at the
    # filer, not another organisation
    if any(w in org for w in _ROLE_WORDS):
        return False
    aliases = [a.lower() for a in company_aliases if a]
    return bool(aliases) and not any(a in org for a in aliases)


def build_snapshot(
    chunk_people: Dict[str, List[Dict[str, Any]]],
    document_id: str,
    ticker: str,
    filing_type: str,
    filing_date: str,
    company_aliases: Iterable[str] = (),
    roster: Optional[Dict[str, Any]] = None,
    use_proxy_officers: bool = False,
) -> FilingSnapshot:
    """Merge per-chunk answers into one snapshot for the filing.

    roster (board_roster.extract_rosters) replaces what the general prompt found where the
    filing's own lists were read: a proxy's directors come from its roster passages, with
    the completeness check recorded; executives come from the executive-officer table when
    the filing has one (a proxy's only with use_proxy_officers, for companies whose 10-K
    incorporates that table by reference).

    company_aliases (e.g. "Applied Materials", "AMAT") lets a CEO title that names
    another organisation be recognised as a director's outside job, not a CEO role.

    - Names are resolved within the filing ("Mr. Huang" → "Jen-Hsun Huang");
      surname-only names with no unique match are dropped.
    - The CEO is whoever is named CEO most often (ties are kept); a stray mention
      of a former CEO in one chunk does not displace the current one. With no
      permanent CEO named, every interim/co-CEO is kept.
    - Directors are only taken from proxies, which list the whole board;
      executives only from 10-Ks, which list the executive officers.
    """
    mentions: List[Dict[str, Any]] = []
    for people in chunk_people.values():
        for p in people:
            name = clean_person_name(p.get("name", ""))
            title = (p.get("title") or "").strip()
            if not name or any(m in title.lower() for m in _FORMER_MARKERS):
                continue
            roles = set(p.get("roles") or [])
            if _title_is_elsewhere(title, company_aliases):
                roles -= {"ceo", "interim_ceo", "executive"}
            mentions.append({"name": name, "roles": roles, "title": title})

    resolved = resolve_surnames(m["name"] for m in mentions)
    canonical: Dict[str, str] = {}          # person key → display name (longest seen)
    ceo_votes: Counter = Counter()
    interim_votes: Counter = Counter()
    roles_by_key: Dict[str, set] = {}
    titles: Dict[str, str] = {}
    for m in mentions:
        full = resolved.get(m["name"])
        if not full or not is_full_name(full):
            continue
        key = person_key(full)
        if len(full) > len(canonical.get(key, "")):
            canonical[key] = full
        roles_by_key.setdefault(key, set()).update(m["roles"])
        if "ceo" in m["roles"]:
            ceo_votes[key] += 1
        if "interim_ceo" in m["roles"]:
            interim_votes[key] += 1
        if m["title"] and len(m["title"]) > len(titles.get(key, "")):
            titles[key] = m["title"]

    snapshot = FilingSnapshot(document_id, ticker, filing_type, filing_date)
    if ceo_votes:
        top = max(ceo_votes.values())
        ceo_keys = [k for k, v in ceo_votes.items() if v == top]
    elif interim_votes:
        # Interim leadership is often shared (co-CEOs), so several people are kept — but
        # only those named at least twice when anyone is (flattened tables put one
        # person's title next to a colleague's name; a single stray reading loses).
        top = max(interim_votes.values())
        ceo_keys = [k for k, v in interim_votes.items() if v >= min(top, 2)]
        snapshot.interim_ceo = True
    else:
        ceo_keys = []
    snapshot.ceo = sorted(canonical[k] for k in ceo_keys)

    for key, roles in roles_by_key.items():
        name = canonical[key]
        # Executives come from 10-Ks ("Information About Our Executive Officers").
        # Proxies discuss named executive officers — including departed ones — and
        # the model tends to tag directors there as executives.
        if not snapshot.is_proxy and key not in ceo_keys and roles & {"executive", "interim_ceo", "ceo"}:
            snapshot.executives.append(name)
        title = titles.get(key, "")
        staff_only = bool(_STAFF_OFFICER_RE.search(title)) and not _BOARD_TITLE_RE.search(title)
        if snapshot.is_proxy and roles & {"director", "chair"} and not (staff_only and key not in ceo_keys):
            snapshot.directors.append(name)
        if key in titles:
            snapshot.titles[name] = titles[key]
    if roster:
        def known(name: str) -> str:
            """The display name already used for this person in the filing, else the roster's."""
            return canonical.get(person_key(name), name)

        if snapshot.is_proxy and roster.get("directors"):
            snapshot.directors = [known(n) for n in roster["directors"]]
            snapshot.directors_complete = bool(roster.get("directors_complete"))
            snapshot.stated_directors = (roster.get("stated") or {}).get("expected")
            snapshot.directors_not_standing = sorted(known(n) for n in roster.get("not_standing") or [])
        officers = roster.get("officers") or []
        snapshot.executives_complete = False
        if officers and (not snapshot.is_proxy or use_proxy_officers):
            snapshot.executives = [known(o["name"]) for o in officers if person_key(o["name"]) not in ceo_keys]
            snapshot.executives_from_proxy = snapshot.is_proxy
            # The table is taken as the whole officer group only if it names the finance chief: KLA's
            # proxy tables list just the officers not discussed in the compensation pages, and a table
            # that ran on to a page not read stops short. Without that, it adds officers and ends none.
            snapshot.executives_complete = roster.get("officers_basis") == OFFICER_TABLE and any(
                _FINANCE_CHIEF.search(o.get("title") or "") for o in officers)
            for o in officers:
                snapshot.titles[known(o["name"])] = o["title"]
    snapshot.executives.sort()
    snapshot.directors.sort()
    return snapshot

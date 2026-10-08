"""
Leadership graph build — CEO, executives and directors with temporal versioning.

For every filing in the manifest:
  1. extract leadership facts from its leadership chunks (local LLM, cached per chunk)
  2. merge them into one snapshot for the filing
Then replay all snapshots in filing-date order into versioned Neo4j edges
(app/graph/temporal.py — Research Contribution #3).

Resumable: stop it any time; a rerun reuses every cached chunk answer.

Usage (from backend/):
    poetry run python ../scripts/build_leadership_graph.py
    poetry run python ../scripts/build_leadership_graph.py --docs DOC-INTC-10-K-2025 DOC-INTC-DEF14A-2025
    poetry run python ../scripts/build_leadership_graph.py --replay-only   # no LLM: rebuild graph from caches
    poetry run python ../scripts/build_leadership_graph.py --force         # ignore caches
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # low-RAM machines crash on OpenBLAS thread start-up

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.graph.board_roster import extract_rosters  # noqa: E402
from app.graph.entity_resolution import load_companies  # noqa: E402
from app.graph.leadership import (  # noqa: E402
    FilingSnapshot, build_snapshot, extract_filing, merge_snapshots, officers_named_in_text, select_chunks,
)
from app.graph.neo4j_client import neo4j_client  # noqa: E402
from app.graph.person_identity import holders_from_snapshots, resolve_identities  # noqa: E402
from app.graph.temporal import edge_history, replay, write_timeline  # noqa: E402
from app.utils.logging import setup_logging  # noqa: E402

CHUNKS_DIR = ROOT / "backend" / "data" / "chunks"
MANIFEST_PATH = ROOT / "data" / "metadata" / "manifest.json"
GRAPH_STATE_PATH = ROOT / "data" / "metadata" / "graph_state.json"
SNAPSHOTS_PATH = ROOT / "data" / "metadata" / "leadership_snapshots.json"
IDENTITIES_PATH = ROOT / "data" / "metadata" / "person_identities.json"


def _filing_texts(manifest: list[dict]):
    """ticker → that company's filings as (document id, running text), read once when first asked for."""
    from app.ingestion.pdf_loader import load_htm
    from app.ingestion.sections import reading_order

    loaded: dict[str, list[tuple[str, str]]] = {}

    def texts(ticker: str) -> list[tuple[str, str]]:
        if ticker not in loaded:
            loaded[ticker] = []
            # proxies first: a director's biography is where the other boards are listed
            for m in sorted((m for m in manifest if m["ticker"].upper() == ticker),
                            key=lambda m: (m["filing_type"] == "10-K", m["filing_date"]), reverse=False):
                pages = load_htm(m["local_path"], m["document_id"], m["filing_type"], m["company"]).pages
                loaded[ticker].append((m["document_id"], reading_order(pages)[0]))
        return loaded[ticker]

    return texts


async def _release_ollama_memory() -> None:
    """Unload the model between filings.

    Over hundreds of long prompts the Ollama runner's memory grows well past the
    model's size (11.6 GB for a 5 GB model in a real run), exhausting the Windows
    commit limit. Unloading frees it; the next request reloads the model (~5-10 s).
    """
    import httpx
    from app.config.settings import settings

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            await client.post(
                f"{settings.ollama_base_url.rstrip('/')}/api/generate",
                json={"model": settings.llm_model, "keep_alive": 0},
            )
    except httpx.HTTPError:
        pass  # best effort: the build still works, just with more memory in use


def _mark_in_graph(doc_ids: list[str], remove: list[str] | None = None) -> None:
    try:
        state = json.loads(GRAPH_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    built = (set(state.get("graph_built", [])) | set(doc_ids)) - set(remove or [])
    state["graph_built"] = sorted(built)
    GRAPH_STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--docs", nargs="*", help="Only these document IDs (default: all in the manifest)")
    parser.add_argument("--force", action="store_true", help="Ignore cached chunk answers")
    parser.add_argument("--replay-only", action="store_true", help="Use cached answers only; no LLM calls")
    parser.add_argument("--rosters", action=argparse.BooleanOptionalAction, default=True,
                        help="Read each filing's own director and officer lists (board_roster.py) and check the "
                             "board against the count the proxy states. On by default: without it a proxy with "
                             "five names found ends the tenure of everyone else (--no-rosters, the old rule)")
    parser.add_argument(
        "--skip-tickers", nargs="*", default=[],
        help="Leave these companies out and clear their leadership edges (e.g. AMAT while its "
             "downloaded filings are the wrong company's)",
    )
    args = parser.parse_args()
    setup_logging()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    companies = load_companies(MANIFEST_PATH)
    skip = {t.upper() for t in args.skip_tickers}
    filings = [
        m for m in manifest
        if (not args.docs or m["document_id"] in args.docs) and m["ticker"].upper() not in skip
    ]
    filings.sort(key=lambda m: (m["ticker"], m["filing_date"]))

    total_chunks = 0
    for m in filings:
        chunks = json.loads((CHUNKS_DIR / m["document_id"] / "chunks.json").read_text(encoding="utf-8"))
        total_chunks += len(select_chunks(chunks, m["filing_type"]))
    print(f"{len(filings)} filings, {total_chunks} leadership chunks selected", flush=True)

    rosters: dict[str, dict] = {}
    left_board: dict[str, list[str]] = {}       # ticker → directors its earlier proxies said were leaving
    built: dict[str, tuple] = {}
    snapshots: list[FilingSnapshot] = []
    # Stored snapshots of filings outside a partial build: earlier executives of the same company
    earlier_stored: list[FilingSnapshot] = []
    if args.docs and SNAPSHOTS_PATH.exists():
        earlier_stored = [FilingSnapshot(**d) for d in json.loads(SNAPSHOTS_PATH.read_text(encoding="utf-8"))
                          if d["document_id"] not in args.docs]
    started = time.time()
    done_chunks = 0
    for i, m in enumerate(filings, 1):
        doc_id = m["document_id"]
        chunk_dir = CHUNKS_DIR / doc_id

        def progress(n: int, total: int, cached: bool) -> None:
            nonlocal done_chunks
            done_chunks += 1
            elapsed = time.time() - started
            print(
                f"  [{i}/{len(filings)}] {doc_id} chunk {n}/{total} {'(cached)' if cached else ''} "
                f"— {done_chunks}/{total_chunks} overall, {elapsed / 60:.1f} min",
                flush=True,
            )

        if args.replay_only:
            cache_file = chunk_dir / "leadership_cache.json"
            if not cache_file.exists():
                print(f"  [{i}/{len(filings)}] {doc_id}: no cache, skipped", flush=True)
                continue
        chunk_people = await extract_filing(
            chunk_dir, m["company"], m["filing_type"], force=args.force, progress=progress,
            llm=_NoLLM() if args.replay_only else None,
        )
        roster = None
        if args.rosters:
            roster = await extract_rosters(chunk_dir, m["company"], m["filing_type"], force=args.force,
                                           llm=_NoLLM() if args.replay_only else None,
                                           known_leavers=left_board.get(m["ticker"], []) + [
                                               n for s in earlier_stored
                                               if s.ticker == m["ticker"] and s.filing_date < m["filing_date"]
                                               for n in s.directors_not_standing])
            rosters[doc_id] = roster
            left_board.setdefault(m["ticker"], []).extend(roster.get("not_standing") or [])
        company_ref = companies.get(m["ticker"].upper())
        snap = build_snapshot(
            chunk_people, doc_id, m["ticker"], m["filing_type"], m["filing_date"],
            company_aliases=company_ref.aliases if company_ref else [m["company"]],
            roster=roster,
        )
        built[doc_id] = (chunk_people, m, company_ref)
        if not snap.is_proxy:
            # Earlier executives this 10-K's extraction missed but its text still names as officers
            earlier = {n for s in snapshots + earlier_stored if s.ticker == snap.ticker for n in s.executives}
            missing = sorted(earlier - set(snap.executives) - set(snap.ceo))
            if missing:
                chunks = json.loads((chunk_dir / "chunks.json").read_text(encoding="utf-8"))
                text = "\n".join(c["text"] for c in chunks if c.get("is_parent"))
                snap.executives_still_named = officers_named_in_text(missing, text)
        snapshots.append(snap)
        if not args.replay_only:
            await _release_ollama_memory()
        print(
            f"DONE {doc_id}: CEO={snap.ceo}{' (interim)' if snap.interim_ceo else ''} "
            f"executives={len(snap.executives)} directors={len(snap.directors)}"
            + (f" still-named={snap.executives_still_named}" if snap.executives_still_named else ""),
            flush=True,
        )

    if args.rosters:
        # A company whose 10-Ks give no executive-officer list (the section is incorporated by
        # reference) takes its officers from the proxies' executive-officer table instead
        for ticker in sorted({s.ticker for s in snapshots}):
            own = [s for s in snapshots + earlier_stored if s.ticker == ticker]
            if any(s.executives_complete for s in own if not s.is_proxy):
                continue                                   # a 10-K gave the executive-officer table
            for i, s in enumerate(snapshots):
                if s.ticker == ticker and s.is_proxy and (rosters.get(s.document_id) or {}).get("officers"):
                    chunk_people, m, company_ref = built[s.document_id]
                    snapshots[i] = build_snapshot(
                        chunk_people, s.document_id, s.ticker, s.filing_type, s.filing_date,
                        company_aliases=company_ref.aliases if company_ref else [m["company"]],
                        roster=rosters[s.document_id], use_proxy_officers=True)
                    print(f"OFFICERS {s.document_id}: {len(snapshots[i].executives)} from the proxy's "
                          f"{rosters[s.document_id].get('officers_basis')} (no table in the 10-K)", flush=True)
        for s in snapshots:
            if s.is_proxy:
                stated = (rosters.get(s.document_id) or {}).get("stated") or {}
                print(f"ROSTER {s.document_id}: stated nominees={stated.get('nominees')} board={stated.get('board')} "
                      f"classified={stated.get('classified')} expected={s.stated_directors} "
                      f"extracted={len(s.directors)} complete={s.directors_complete}"
                      + (f" not-standing={s.directors_not_standing}" if s.directors_not_standing else ""), flush=True)

    # A partial build (--docs) keeps the stored snapshots of every other filing, and replays the
    # full history of the companies it touched — not just the filings named on the command line
    stored = []
    if args.docs and SNAPSHOTS_PATH.exists():
        stored = json.loads(SNAPSHOTS_PATH.read_text(encoding="utf-8"))
    all_snapshots, _ = merge_snapshots(stored, snapshots)
    SNAPSHOTS_PATH.write_text(
        json.dumps([s.__dict__ for s in all_snapshots], indent=1, ensure_ascii=False), encoding="utf-8"
    )

    # Who is the same person across companies is decided over the whole corpus, so every company is
    # replayed — a new filing can show that two companies' namesakes are, or are not, one person
    to_replay = [s for s in all_snapshots if s.ticker.upper() not in skip]
    identities = resolve_identities(holders_from_snapshots(to_replay), companies, _filing_texts(manifest))
    for d in identities["decisions"]:
        print(f"IDENTITY {'same' if d['same'] else 'different'}: {' / '.join(d['names'])} at "
              f"{' and '.join(d['tickers'])} — {d['reason']}"
              + (f" [{d['document_id']}: {d['quote'][:300]}]" if d.get("quote") else ""), flush=True)
    IDENTITIES_PATH.write_text(json.dumps({
        "rule": "People with the same name at two companies are one person only when their middle initials do "
                "not conflict and a filing of one company names the other company in that person's passage.",
        "decisions": identities["decisions"],
        "node_ids": {f"{t}|{k}": node for (t, k), node in sorted(identities["ids"].items())
                     if any(d["key"] == k for d in identities["decisions"])},
    }, indent=1, ensure_ascii=False), encoding="utf-8")

    timeline = replay(to_replay)
    await neo4j_client.connect()
    try:
        stats = await write_timeline(neo4j_client, companies, timeline, clear_tickers=skip, identities=identities["ids"])
    finally:
        await neo4j_client.close()
    _mark_in_graph([s.document_id for s in snapshots], remove=[m["document_id"] for m in manifest if m["ticker"].upper() in skip])

    print("\nGRAPH", json.dumps(stats))
    for ticker in sorted({s.ticker for s in snapshots}):
        history = edge_history(timeline, ticker, "HAS_CEO")
        print(f"  {ticker} CEO history: " + "; ".join(f"{n} {f}→{t or 'now'}" for n, f, t in history))
    print(f"Snapshots saved to {SNAPSHOTS_PATH}")


class _NoLLM:
    """Stand-in for --replay-only: any uncached chunk contributes nothing."""

    async def generate_structured(self, **kwargs):
        raise RuntimeError("replay-only: chunk not cached")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())

"""
GRACE evaluation — the 50-question set through ablation modes A-F.

Produces a results table comparing the agentic system with the vector-only
baseline: answer correctness (LLM judge), key-term recall, RAGAS metrics
(faithfulness, answer relevancy, context precision — reimplemented, local
judge), tool-selection accuracy and escalation-catch rate.

Resumable: records are appended per question; rerun with --resume <dir>.
Stop the API server first on low-RAM machines (this loads its own models).

Usage (from backend/):
    poetry run python ../scripts/run_evaluation.py                       # all 50 × modes A-F
    poetry run python ../scripts/run_evaluation.py --modes A D --limit 5  # quick check
    poetry run python ../scripts/run_evaluation.py --set heldout --modes A D   # held-out generalisation set
    poetry run python ../scripts/run_evaluation.py --categories temporal --no-ragas
    poetry run python ../scripts/run_evaluation.py --resume eval/results/20260930T120000Z_evaluation
Outputs (in the run directory): evaluation_results.json/.csv, records.jsonl,
tool_trace_logs.jsonl, escalation_logs.jsonl, provenance_logs.jsonl.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.evaluation.ablations import MODES  # noqa: E402
from app.evaluation.dataset import default_path, load_eval_set  # noqa: E402
from app.evaluation.runner import export, format_table, load_records, run_one  # noqa: E402
from app.graph.neo4j_client import neo4j_client  # noqa: E402
from app.utils.logging import setup_logging  # noqa: E402
from app.vector.chroma_client import chroma_client  # noqa: E402

RESULTS = ROOT / "backend" / "eval" / "results"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modes", nargs="*", default=list(MODES), choices=list(MODES))
    parser.add_argument("--ids", nargs="*")
    parser.add_argument("--categories", nargs="*")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--no-ragas", action="store_true", help="Skip the RAGAS metrics (≈3 extra LLM calls each)")
    parser.add_argument("--resume", help="Existing run directory to continue")
    parser.add_argument("--set", dest="question_set", choices=["eval", "heldout"], default="eval",
                        help="eval = the 50-question set; heldout = 25 questions never used for tuning")
    args = parser.parse_args()
    setup_logging()

    set_path = None if args.question_set == "eval" else default_path().with_name("heldout_set.json")
    items = load_eval_set(path=set_path, ids=args.ids, categories=args.categories, limit=args.limit)
    suffix = "_evaluation" if args.question_set == "eval" else "_heldout"
    out_dir = Path(args.resume) if args.resume else RESULTS / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + suffix)
    out_dir.mkdir(parents=True, exist_ok=True)
    records_path = out_dir / "records.jsonl"
    done = {(r["id"], r["mode"]) for r in load_records(records_path)}

    todo = [(item, MODES[m]) for m in args.modes for item in items if (item.id, m) not in done]
    print(f"{len(items)} questions × {len(args.modes)} modes; {len(done)} done, {len(todo)} to run → {out_dir}",
          flush=True)

    await neo4j_client.connect()
    # The API connects Chroma in its lifespan; here every mode needs it, not just the baseline
    chroma_client.connect()
    try:
        for n, (item, mode) in enumerate(todo, 1):
            record = await run_one(item, mode, with_ragas=not args.no_ragas)
            with records_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            c = record["correctness"]
            print(f"[{n}/{len(todo)}] {mode.key} {item.id} {c.get('verdict'):9} "
                  f"terms={record['key_term_recall']} tools={record.get('tools')} "
                  f"{record['latency_s']}s :: {item.question[:60]}", flush=True)
    finally:
        await neo4j_client.close()

    summary = export(load_records(records_path), out_dir)
    print("\n" + format_table(summary))
    print(f"\nResults: {out_dir}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())

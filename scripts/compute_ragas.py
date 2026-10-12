"""
RAGAS metrics for finished runs — faithfulness, answer relevancy and context precision, computed
from the answers and contexts already saved in each run's records.jsonl.

Nothing is re-answered and no verdict is touched: the scores go to ragas.jsonl in the run
directory (one line per question and mode; a rerun continues where it stopped), and a summary
per mode is printed and written as a table.

The metrics are the reimplementation in app/evaluation/ragas_eval.py with the fixed local judge.
Each saved context is shown to the judge in full (1,500 characters, the length at which contexts
are saved): at the module's older default of 500 a statement supported by the second half of a
passage, or by the later rows of a graph result, would be marked unsupported.

Two passes, so the judge and the embedding model are each loaded once (they do not fit on a 6 GB
GPU together): first everything the judge does, for every answer; then the similarities that
answer relevancy needs.

Usage (from backend/):
    poetry run python ../scripts/compute_ragas.py --set heldout_v4 eval/results/*_heldout_v4_step5-seed4* \
        --modes A D --judge-model qwen2.5:7b --out eval/results/ragas_heldout_v4.md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402
from app.evaluation import ragas_eval  # noqa: E402
from app.evaluation.dataset import HELDOUT_V3, HELDOUT_V4, default_path, load_eval_set, verify_frozen  # noqa: E402
from app.utils.logging import setup_logging  # noqa: E402

SETS = {"eval": None, "heldout": "heldout_set.json", "heldout_v3": HELDOUT_V3, "heldout_v4": HELDOUT_V4}
METRICS = ("faithfulness", "answer_relevancy", "context_precision")
Key = Tuple[str, str]


def _mean(values: List[Optional[float]]) -> Optional[float]:
    kept = [v for v in values if v is not None]
    return round(sum(kept) / len(kept), 3) if kept else None


def summarise(scores: Dict[str, List[Dict[str, Any]]], modes: List[str]) -> str:
    """Markdown: per mode, the mean over runs of each run's mean, the range across runs, and how many were scored."""
    lines = ["| Mode | Runs | Answers | " + " | ".join(m.replace("_", " ") for m in METRICS) + " |",
             "|---|---|---|" + "---|" * len(METRICS)]
    for mode in modes:
        per_run = {run: [r for r in rows if r["mode"] == mode] for run, rows in scores.items()}
        per_run = {run: rows for run, rows in per_run.items() if rows}
        if not per_run:
            continue
        cells = []
        for metric in METRICS:
            run_means = [m for m in (_mean([r.get(metric) for r in rows]) for rows in per_run.values()) if m is not None]
            if not run_means:
                cells.append("—")
                continue
            scored = sum(1 for rows in per_run.values() for r in rows if r.get(metric) is not None)
            spread = f" ({min(run_means):.2f}–{max(run_means):.2f})" if len(run_means) > 1 else ""
            cells.append(f"{sum(run_means) / len(run_means):.2f}{spread}, n={scored}")
        lines.append(f"| {mode} | {len(per_run)} | {sum(len(rows) for rows in per_run.values())} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


async def _guarded(row: Dict[str, Any], name: str, coro: Any) -> Any:
    """A metric whose model call fails is recorded as missing, with the error, and the run goes on."""
    try:
        return await coro
    except Exception as e:  # noqa: BLE001
        row[f"{name}_error"] = str(e)[:200]
        return None


async def judge_row(record: Dict[str, Any], item: Any, judge_model: str, context_chars: int) -> Dict[str, Any]:
    contexts = record.get("contexts") or []
    answer = record.get("answer", "")
    row: Dict[str, Any] = {"id": record["id"], "mode": record["mode"], "category": record.get("category"),
                           "judge_model": judge_model, "context_chars": context_chars}
    row["faithfulness"] = await _guarded(row, "faithfulness", ragas_eval.faithfulness(answer, contexts))
    row["context_precision"] = await _guarded(
        row, "context_precision", ragas_eval.context_precision(item.question, item.expected_answer, contexts))
    row["relevancy_questions"] = await _guarded(row, "answer_relevancy", ragas_eval.generated_questions(answer)) or []
    return row


def _write(path: Path, rows: List[Dict[str, Any]]) -> None:
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(path)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--set", dest="question_set", choices=list(SETS), required=True)
    parser.add_argument("--modes", nargs="*", default=["A", "D"])
    parser.add_argument("--judge-model", default="qwen2.5:7b")
    parser.add_argument("--context-chars", type=int, default=1500)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    setup_logging()
    settings.eval_judge_model = args.judge_model
    ragas_eval.CONTEXT_CHARS = args.context_chars

    set_file = SETS[args.question_set]
    if isinstance(set_file, Path):
        print(f"{args.question_set} verified, SHA-256", verify_frozen(set_file), flush=True)
    path = None if set_file is None else (set_file if isinstance(set_file, Path) else default_path().with_name(set_file))
    items = {i.id: i for i in load_eval_set(path=path)}

    # ── Pass 1: the judge ─────────────────────────────────────────────────────
    rows_by_run: Dict[str, Dict[Key, Dict[str, Any]]] = {}
    files: Dict[str, Path] = {}
    others: Dict[str, List[Dict[str, Any]]] = {}
    wanted: Dict[str, List[Key]] = {}
    started, done = time.time(), 0
    for run in args.runs:
        records = [json.loads(line) for line in (run / "records.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        records = [r for r in records if r["mode"] in args.modes and r["id"] in items]
        out_path = run / "ragas.jsonl"
        known: Dict[Key, Dict[str, Any]] = {}
        other: List[Dict[str, Any]] = []
        if out_path.exists():
            for line in out_path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("context_chars") == args.context_chars and row.get("judge_model") == args.judge_model:
                    known[(row["id"], row["mode"])] = row
                else:
                    other.append(row)
        print(f"{run.name}: {len(records)} answers, {sum(1 for r in records if (r['id'], r['mode']) in known)} already judged", flush=True)
        with out_path.open("a", encoding="utf-8") as f:
            for record in records:
                key = (record["id"], record["mode"])
                if key in known:
                    continue
                known[key] = await judge_row(record, items[record["id"]], args.judge_model, args.context_chars)
                f.write(json.dumps(known[key], ensure_ascii=False) + "\n")
                f.flush()
                done += 1
                if done % 10 == 0:
                    print(f"  {done} judged, {(time.time() - started) / 60:.1f} min", flush=True)
        rows_by_run[run.name], files[run.name], others[run.name] = known, out_path, other
        wanted[run.name] = [(r["id"], r["mode"]) for r in records]

    # ── Pass 2: the similarities for answer relevancy ─────────────────────────
    embedded = 0
    for name, known in rows_by_run.items():
        for key in wanted[name]:
            row = known[key]
            if row.get("answer_relevancy") is None and row.get("relevancy_questions"):
                row["answer_relevancy"] = await _guarded(
                    row, "answer_relevancy", ragas_eval.question_similarity(items[key[0]].question, row["relevancy_questions"]))
                embedded += 1
            row.setdefault("answer_relevancy", None)
        _write(files[name], others[name] + list(known.values()))
    print(f"answer relevancy computed for {embedded} answers, {(time.time() - started) / 60:.1f} min in all", flush=True)

    scores = {name: [known[key] for key in wanted[name]] for name, known in rows_by_run.items()}
    table = summarise(scores, args.modes)
    print("\n" + table)
    if args.out:
        args.out.write_text(
            f"# RAGAS metrics, {args.question_set} (reimplemented; judge {args.judge_model}, temperature 0)\n\n"
            f"Computed by `scripts/compute_ragas.py` from the saved answers and contexts of: "
            + ", ".join(f"`{name}`" for name in scores) + ".\n\n"
            "Each cell: mean over runs of the run's mean (lowest–highest run), and the number of answers scored. "
            f"Contexts shown to the judge: up to 8, {args.context_chars} characters each.\n\n" + table + "\n", encoding="utf-8")
        print(f"→ {args.out}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())

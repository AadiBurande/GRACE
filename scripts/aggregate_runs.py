"""
Aggregate repeated evaluation runs (Phase 4): mean and range per category, with n.

Each run directory holds one pass over the same question set (e.g. one seed).
For every mode found, the report gives answer correctness per category as the
mean over the runs and the range (lowest – highest run), the number of
questions n, key-term recall, and — separately, as the scoring rule in
backend/eval/ANALYSIS.md requires — the clarification requests per run.

--sample N draws N judge-graded records (never rule-graded ones) with a fixed
seed and writes them, with question, reference, answer and verdict, to a file
for the hand-check of the judge.

Usage (from backend/):
    poetry run python ../scripts/aggregate_runs.py eval/results/<run_seed42> eval/results/<run_seed43> ...
        [--modes A D] [--out report.md] [--sample 20 --sample-seed 2026 --sample-out handcheck.md]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.evaluation.metrics import is_clarification_request  # noqa: E402
from app.evaluation.runner import load_records  # noqa: E402


def _mean(values: List[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def run_scores(records: List[Dict[str, Any]], mode: str) -> Dict[str, Dict[str, Any]]:
    """category → {n, correctness, key_terms} for one run and mode ("all" included)."""
    rows = [r for r in records if r["mode"] == mode and r["correctness"].get("score") is not None]
    out: Dict[str, Dict[str, Any]] = {}
    for cat in sorted({r["category"] for r in rows}) + ["all"]:
        rs = rows if cat == "all" else [r for r in rows if r["category"] == cat]
        out[cat] = {"n": len(rs), "correctness": _mean([r["correctness"]["score"] for r in rs]),
                    "key_terms": _mean([r["key_term_recall"] for r in rs])}
    return out


def aggregate(runs: List[List[Dict[str, Any]]], mode: str) -> Dict[str, Dict[str, Any]]:
    """category → n, mean and range of correctness over the runs, mean key-term recall."""
    per_run = [run_scores(records, mode) for records in runs]
    per_run = [p for p in per_run if p.get("all", {}).get("n")]
    out: Dict[str, Dict[str, Any]] = {}
    for cat in (per_run[0] if per_run else {}):
        scores = [p[cat]["correctness"] for p in per_run if cat in p]
        out[cat] = {"n": per_run[0][cat]["n"], "runs": len(scores), "mean": _mean(scores),
                    "low": min(scores), "high": max(scores),
                    "key_terms": _mean([p[cat]["key_terms"] for p in per_run if cat in p])}
    return out


def clarifications(runs: List[List[Dict[str, Any]]], mode: str) -> List[Dict[str, int]]:
    """Per run: clarification requests, and how many the rule scored correct."""
    out = []
    for records in runs:
        asked = [r for r in records if r["mode"] == mode and is_clarification_request(r.get("answer") or "")]
        out.append({"requests": len(asked), "correct_by_rule": sum(1 for r in asked if r["correctness"].get("score") == 1.0),
                    "ids": sorted(r["id"] for r in asked)})
    return out


def _cell(a: Optional[Dict[str, Any]]) -> str:
    if not a or a["mean"] is None:
        return "—"
    return f"{a['mean']:.2f} ({a['low']:.2f}–{a['high']:.2f})"


def report(run_dirs: List[Path], modes: List[str]) -> str:
    runs = [load_records(d / "records.jsonl") for d in run_dirs]
    present = [m for m in modes if any(r["mode"] == m for records in runs for r in records)]
    agg = {m: aggregate(runs, m) for m in present}
    cats = [c for c in next(iter(agg.values())) if c != "all"] + ["all"]
    lines = ["## Answer correctness: mean over runs (lowest – highest run)", "",
             "Runs: " + ", ".join(f"`{d.name}`" for d in run_dirs), "",
             "| Category | n | " + " | ".join(f"{m} ({agg[m]['all']['runs']} run{'s' if agg[m]['all']['runs'] != 1 else ''})"
                                           for m in present) + " |",
             "|---|---|" + "---|" * len(present)]
    for cat in cats:
        n = next((agg[m][cat]["n"] for m in present if cat in agg[m]), 0)
        lines.append(f"| {cat} | {n} | " + " | ".join(_cell(agg[m].get(cat)) for m in present) + " |")
    lines += ["", "## Key-term recall (mean over runs)", "", "| Category | " + " | ".join(present) + " |",
              "|---|" + "---|" * len(present)]
    for cat in cats:
        lines.append(f"| {cat} | " + " | ".join(
            f"{agg[m][cat]['key_terms']:.2f}" if cat in agg[m] and agg[m][cat]["key_terms"] is not None else "—"
            for m in present) + " |")
    lines += ["", "## Clarification requests (reported separately; correct only if the reference marks the question "
              "ambiguous)", "", "| Mode | per run: requests (correct by rule) | questions |", "|---|---|---|"]
    for m in present:
        cl = [c for c, records in zip(clarifications(runs, m), runs) if any(r["mode"] == m for r in records)]
        ids = sorted({i for c in cl for i in c["ids"]})
        lines.append(f"| {m} | " + ", ".join(f"{c['requests']} ({c['correct_by_rule']})" for c in cl)
                     + f" | {', '.join(ids) or '—'} |")
    return "\n".join(lines) + "\n"


def sample_for_handcheck(run_dirs: List[Path], modes: List[str], n: int, seed: int, items: Dict[str, Any]) -> str:
    pool = []
    for d in run_dirs:
        for r in load_records(d / "records.jsonl"):
            c = r["correctness"]
            if r["mode"] in modes and c.get("verdict") in ("correct", "partial", "incorrect") and "judged_by" not in c:
                pool.append((d.name, r))
    pool.sort(key=lambda x: (x[0], x[1]["mode"], x[1]["id"]))
    picked = random.Random(seed).sample(pool, min(n, len(pool)))
    lines = [f"# Hand-check of {len(picked)} judge verdicts (seed {seed}, drawn from {len(pool)} judge-graded records)", ""]
    for k, (run, r) in enumerate(picked, 1):
        ref = items.get(r["id"])
        lines += [f"## {k}. {r['id']} · mode {r['mode']} · {run}", "", f"**Question:** {r['question']}", "",
                  f"**Reference:** {ref.expected_answer if ref else '?'}", "",
                  f"**Answer:** {(r.get('answer') or '').strip()[:1500]}", "",
                  f"**Judge:** {r['correctness']['verdict']} — {r['correctness'].get('reason', '')}", "",
                  "**Hand-check:** ", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--modes", nargs="*", default=["A", "B", "C", "D", "E", "F"])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--sample", type=int, default=0)
    parser.add_argument("--sample-seed", type=int, default=2026)
    parser.add_argument("--sample-out", type=Path)
    parser.add_argument("--set", dest="question_set", default="heldout_v3")
    args = parser.parse_args()
    text = report(args.runs, args.modes)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)
    if args.sample and args.sample_out:
        from app.evaluation.dataset import HELDOUT_V3, HELDOUT_V4, default_path, load_eval_set

        path = {"heldout_v3": HELDOUT_V3, "heldout_v4": HELDOUT_V4, "eval": default_path(),
                "heldout": default_path().with_name("heldout_set.json")}[args.question_set]
        items = {i.id: i for i in load_eval_set(path)}
        args.sample_out.write_text(sample_for_handcheck(args.runs, args.modes, args.sample, args.sample_seed, items),
                                   encoding="utf-8")
        print(f"hand-check sample: {args.sample_out}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()

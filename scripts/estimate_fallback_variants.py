"""
What the baseline fallback variants would score, from one evaluation run's logged answers.

A run with modes A and D holds, for every question, GRACE's answer and the
baseline's answer under identical conditions. A fallback variant answers some
questions with the baseline instead of GRACE, so its score follows by
substituting A's verdict for D's on exactly those questions:

  plain        text questions about one named company (decomposition.plain_text_question)
  low_conf     every sub-question scored below the confidence threshold
  unverified   GRACE verified no claim (or answered "not enough evidence")

Answers that already took the fallback in the run (answer_path) are counted as run.
For "the company" questions the live fallback asks the baseline the rewritten
question (company named); A answered the original wording, so those few are approximate.

Usage (from backend/):
    poetry run python ../scripts/estimate_fallback_variants.py eval/results/<run> [<run> ...]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.agents.decomposition import plain_text_question  # noqa: E402
from app.config.settings import settings  # noqa: E402
from app.graph.neo4j_client import neo4j_client  # noqa: E402
from app.tools.schema_tool import fetch_live_schema, format_schema_for_prompt  # noqa: E402

V = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}
INSUFFICIENT = "The indexed filings don't contain enough evidence"


def rules(schema: str) -> Dict[str, object]:
    def low_conf(r: dict) -> bool:
        scores = list((r.get("confidence_scores") or {}).values())
        return bool(scores) and max(scores) < settings.confidence_threshold

    def unverified(r: dict) -> bool:
        if r.get("answer_path") == "baseline_fallback":
            return True
        verified = any(c.get("verified") for c in r.get("claims") or [])
        return bool(r.get("sub_questions")) and (not verified or (r.get("answer") or "").startswith(INSUFFICIENT))

    return {"plain": lambda r: plain_text_question(r["question"], schema), "low_conf": low_conf,
            "unverified": unverified}


def estimate(records: List[dict], schema: str) -> Dict[str, dict]:
    by = {(r["id"], r["mode"]): r for r in records}
    pairs = [(by[(i, "D")], by[(i, "A")]) for (i, m) in by if m == "D" and (i, "A") in by]
    pairs = [(d, a) for d, a in pairs if d["correctness"].get("verdict") in V and a["correctness"].get("verdict") in V]
    out = {"as_run": {"n": len(pairs), "D": round(sum(V[d["correctness"]["verdict"]] for d, _ in pairs) / len(pairs), 3),
                      "A": round(sum(V[a["correctness"]["verdict"]] for _, a in pairs) / len(pairs), 3),
                      "paths": {p: sum(1 for d, _ in pairs if (d.get("answer_path") or "grace") == p)
                                for p in ("grace", "baseline", "baseline_fallback")}}}
    for name, rule in rules(schema).items():
        hit = [(d, a) for d, a in pairs if rule(d)]
        if not hit:
            out[name] = {"questions": 0}
            continue
        d_on = sum(V[d["correctness"]["verdict"]] for d, _ in hit) / len(hit)
        a_on = sum(V[a["correctness"]["verdict"]] for _, a in hit) / len(hit)
        total = sum(V[(a if rule(d) else d)["correctness"]["verdict"]] for d, a in pairs) / len(pairs)
        out[name] = {"questions": len(hit), "grace_on_them": round(d_on, 3), "baseline_on_them": round(a_on, 3),
                     "D_overall_with_variant": round(total, 3),
                     "baseline_better": [d["id"] for d, a in hit if V[a["correctness"]["verdict"]] > V[d["correctness"]["verdict"]]],
                     "grace_better": [d["id"] for d, a in hit if V[d["correctness"]["verdict"]] > V[a["correctness"]["verdict"]]]}
    return out


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()
    await neo4j_client.connect()
    schema = format_schema_for_prompt(await fetch_live_schema())
    await neo4j_client.close()
    for run in args.runs:
        records = [json.loads(l) for l in (run / "records.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        print(run.name, json.dumps(estimate(records, schema), indent=1))


if __name__ == "__main__":
    asyncio.run(main())

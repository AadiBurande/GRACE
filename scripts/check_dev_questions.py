"""
Blind check that development questions stay clear of the frozen held-out sets.

A question used to try the system out during development must not be a held-out question in
other words. This script compares each question given on the command line with every question
of heldout_v3.jsonl and heldout_v4.jsonl and prints only a verdict — never the held-out text —
so the frozen sets stay unread:

  AVOID   close in wording to a held-out question, or about the same company and the same kind
          of business relationship as a held-out v4 question
  ok      neither

Usage (from backend/):
    poetry run python ../scripts/check_dev_questions.py "Who are NVIDIA's competitors?" "…"
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.tools.leadership_query import companies_in  # noqa: E402
from app.tools.relationship_lookup import detect_relation  # noqa: E402

EVAL = ROOT / "backend" / "eval"
STOP = set("the a an of in is are was were did do does how much many what which who and or to for its by from on as "
           "with it each at that their".split())
CLOSE = 0.6


def words(question: str) -> set:
    return {w for w in re.findall(r"[a-z0-9&]+", question.lower()) if w not in STOP}


def main() -> None:
    held = []
    for name in ("heldout_v4.jsonl", "heldout_v3.jsonl"):
        for line in (EVAL / name).read_text(encoding="utf-8").splitlines():
            if line.strip():
                held.append((name, json.loads(line)["question"]))
    for question in sys.argv[1:]:
        mine, tickers, relation = words(question), set(companies_in(question)), detect_relation(question)
        overlap, same_topic = 0.0, False
        for name, other in held:
            theirs = words(other)
            overlap = max(overlap, len(mine & theirs) / max(1, len(mine | theirs)))
            if name == "heldout_v4.jsonl" and tickers and relation \
                    and tickers == set(companies_in(other)) and relation == detect_relation(other):
                same_topic = True
        verdict = "AVOID" if overlap >= CLOSE or same_topic else "ok   "
        print(f"{verdict}  wording overlap {overlap:.2f}; same company and relationship as a v4 question: "
              f"{'yes' if same_topic else 'no'}  | {question}")


if __name__ == "__main__":
    main()

# GRACE evaluation — analysis log

Run-by-run analyses live next to their results (`backend/eval/results/<run>/ANALYSIS.md`). This file records the evaluation sets, the frozen held-out set, and the cross-run conclusions.

## Evaluation sets

| Set | File | Items | Role |
|---|---|---|---|
| Eval set | `backend/data/evaluation/eval_set.json` | 50 | Development set; fixes were made while looking at it |
| Held-out v1 | `backend/data/evaluation/heldout_set.json` | 25 | Written 2026-10-02 after the generalisation fixes. Inspected after its run (D 0.68 vs A 0.70), so it now counts as development data |
| **Held-out v3** | `backend/eval/heldout_v3.jsonl` | 50 | **Frozen.** The only set used for the final comparison (Phase 4) |

## Frozen held-out sets

| File | SHA-256 | Frozen | Commit / tag |
|---|---|---|---|
| `backend/eval/heldout_v3.jsonl` | `010032f53a0e5cf4609ea3af53cc299bc0715cca70644672948072ad2a642641` | 2026-10-02 | `eb9b00b` / `heldout-v3-frozen` |

**Rules:**
- The file is never edited, and nothing is tuned against it.
- `backend/tests/unit/test_frozen_heldout.py` fails if its hash changes.
- Phase 4 verifies the hash before running.
- The file is stored without line-ending conversion (`.gitattributes`), so the hash holds on every checkout.

### How held-out v3 was built
- **Source:** written from the filings only. Text was read from `backend/data/chunks/*/chunks.json` and checked against the leadership snapshots. GRACE was not run on these questions, and no answers were inspected.
- **Citations:** every reference answer cites verbatim filing quotes (80 in total). `scripts/verify_eval_citations.py backend/eval/heldout_v3.jsonl` reports 0 missing.
- **Chart questions:** reference values come from the data tables the filings print under each chart (e.g. NVIDIA S&P 500 $200.33 vs Nasdaq 100 $206.01). For the pay-versus-performance charts, the values come from the proxies' pay-for-performance tables, so readings can be scored exactly. Each question's chart image exists in `backend/data/images/`.
- **Wording:** checked against the 75 earlier questions. The highest word overlap is 0.38 after rewording three questions that shared phrasing.
- **Board and change facts:** confirmed in filing text, not taken from the graph alone. Several graph snapshot diffs turned out to be extraction noise and were discarded:
  - "Barbara Novick left Intel's board", "Eric Brandt left Lam's board" and "Harry You left Broadcom's board" were all wrong.
  - Two real overlaps the graph misses were included: Mark Fields (Qualcomm and Lam Research) and Robert Swan (Micron director, former Intel CEO).

| Category | n | What it tests |
|---|---|---|
| implicit_company | 10 | Company described, not named. Includes one genuinely ambiguous case (four Santa Clara companies) where the right answer is to ask |
| role_wording | 10 | General Counsel / Chief Legal Officer / COO / principal financial, accounting and executive officer, in varied wording |
| strategy_text | 12 | Why / how / strategy, answered from 10-K prose |
| chart | 8 | Stock-performance graphs (including two near-overlapping lines) and dense pay-versus-performance charts |
| board_comparison | 5 | Directors shared across companies, former roles elsewhere, and one "no overlap" case |
| change_over_time | 5 | Board and officer changes between consecutive filings |

Small categories (n = 5–12) are noisy; report them with n.

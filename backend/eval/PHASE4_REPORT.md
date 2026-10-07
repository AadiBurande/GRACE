# Phase 4 — held-out evaluation: results

2026-10-08. The frozen held-out set v3 (`backend/eval/heldout_v3.jsonl`, 50 questions) was run for the first time, following the protocol fixed in `ANALYSIS.md` beforehand. Its SHA-256 matched before every run and still matches (`010032f5…2a642641`). Nothing was changed or tuned after the runs.

## Summary

- **GRACE (D) scored 0.61 and the vector-only baseline (A) 0.56** — mean answer correctness over three runs each.
- **The difference is not statistically reliable.** D − A is +0.06 with a 95% bootstrap interval of −0.03 to +0.14 over the 50 questions. D is better on 14 questions, worse on 11, equal on 25.
- **One clear win:** questions that do not name the company (0.55 vs 0.32).
- **The graph advantage seen on the old sets did not carry over.** Board comparisons 0.50 vs 0.43 and changes over time 0.50 vs 0.50, against 1.00 vs 0.38 and 1.00 vs 0.67 on held-out v1.
- **No ablation differs measurably from the full system** (B, C, E, F: 0.60–0.62, one run each).
- **GRACE costs about four to five times the baseline's time** per question (22.8–28.5 s against 5.0–8.0 s).
- **The judge is imperfect:** I disagree with 5 of 20 sampled verdicts, and 4 of the 5 are lenient verdicts on D answers.

## Method

- **Configuration:** the fixed one in `ANALYSIS.md`, local models only (no API key is configured, so there is no API run to report separately).
  - Answers and charts: `qwen3.5:4b`, thinking off, context 8192, Qwen's recommended sampling.
  - Embeddings: `embeddinggemma` over `graphrag_chunks_embgemma`.
  - Reranker: `bge-reranker-v2-m3` on the GPU, 20 → 8 candidates, the same for A and GRACE.
  - Judge: `qwen2.5:7b`, temperature 0, for every run.
  - Runtime: Ollama 0.40.0. Code at commit `71f292c`.
- **Runs** (`backend/eval/results/`):

  | Run | Modes | Seed |
  |---|---|---|
  | `20261007T193621Z_heldout_v3_phase4-seed42` | A, D | 42 |
  | `20261007T200258Z_heldout_v3_phase4-seed43` | A, D | 43 |
  | `20261007T203456Z_heldout_v3_phase4-seed44` | A, D | 44 |
  | `20261007T210851Z_heldout_v3_phase4-ablations` | B, C, E, F | 42 |

- **Scoring:** correct 1, partial 0.5, incorrect 0. The clarification rule was applied by rule, not by the judge. RAGAS metrics were not run.
- **Generated tables:** `phase4_core_aggregate.md`, `phase4_ablations_seed42.md`, `phase4_runs_comparison.md`, `phase4_handcheck_sample.md`.

## Results: A against D, three runs each

Mean answer correctness, with the lowest and highest run in brackets.

| Category | n | A (baseline) | D (GRACE) | Key-term recall A | Key-term recall D |
|---|---|---|---|---|---|
| implicit_company ("the company" not named) | 10 | 0.32 (0.30–0.35) | **0.55** (0.50–0.60) | 0.34 | 0.49 |
| role_wording | 10 | 0.68 (0.65–0.70) | 0.65 (0.60–0.70) | 0.68 | 0.65 |
| strategy_text | 12 | 0.72 (0.71–0.75) | 0.78 (0.75–0.79) | 0.56 | 0.66 |
| chart | 8 | 0.56 (0.38–0.69) | 0.54 (0.38–0.69) | 0.50 | 0.42 |
| board_comparison | 5 | 0.43 (0.40–0.50) | 0.50 (0.50–0.50) | 0.47 | 0.30 |
| change_over_time | 5 | 0.50 (0.40–0.60) | 0.50 (0.40–0.60) | 0.57 | 0.57 |
| **all** | **50** | **0.56 (0.52–0.59)** | **0.61 (0.60–0.62)** | 0.52 | 0.54 |

Per run: A 0.52, 0.59, 0.56; D 0.62, 0.62, 0.60.

How to read this:

- **Small categories are noisy.** With n = 5, one question moves a category by 0.20; with n = 8, by 0.125.
- **The range covers run-to-run variation only** (seed), not the uncertainty from having 50 questions. The bootstrap interval above covers the latter.
- **D varies less between runs than A** (range 0.02 against 0.07).

### Clarification requests (reported separately)

| Mode | Requests per run | Correct by the rule | Questions |
|---|---|---|---|
| A | 0, 0, 0 | — | — |
| D | 2, 2, 2 | 1, 1, 1 | H3-05, H3-10 |

- **H3-10** is marked ambiguous in its reference, so asking counts as correct.
- **H3-05** was answerable (Intel, via its CEO's previous post at Cadence), so asking counts as wrong.
- Modes B, C, E and F made the same two requests.

## Results: ablations, one run each (seed 42)

Shown next to the seed-42 runs of A and D, which use the same seed.

| Category | n | A | B no escalation | C no vision | D full | E no temporal graph | F no schema guidance |
|---|---|---|---|---|---|---|---|
| implicit_company | 10 | 0.35 | 0.50 | 0.50 | 0.50 | 0.50 | 0.50 |
| role_wording | 10 | 0.70 | 0.70 | 0.70 | 0.70 | 0.65 | 0.80 |
| strategy_text | 12 | 0.71 | 0.79 | 0.79 | 0.79 | 0.79 | 0.83 |
| chart | 8 | 0.38 | 0.56 | 0.56 | 0.56 | 0.44 | 0.56 |
| board_comparison | 5 | 0.40 | 0.40 | 0.50 | 0.50 | 0.70 | 0.20 |
| change_over_time | 5 | 0.40 | 0.50 | 0.50 | 0.50 | 0.40 | 0.50 |
| **all** | **50** | **0.52** | **0.61** | **0.62** | **0.62** | **0.60** | **0.62** |

- **No component shows a measurable contribution on this set.** All five GRACE variants fall between 0.60 and 0.62; D's own three runs span 0.60–0.62.
- **Single runs:** the category differences (for example E 0.70 and F 0.20 on board comparisons, n = 5) are one or two questions each and should not be read as effects.
- **Vision off scored the same as vision on** for charts (0.56), so chart questions were mostly answered from the filings' text and tables.

## Failures and regressions (D)

Read from the saved answers after the runs; nothing was changed in response.

- **Baseline fallback fired on 30 of 150 D answers and those scored 0.18**, against 0.72 for the other 120. The fallback fires when GRACE verified nothing, which on this set marks questions the baseline also gets wrong.
- **Graph lookups that returned nothing:**
  - H3-41 (director on both Qualcomm's and Lam Research's boards: Mark Fields) — 0 in all runs.
  - H3-43 (Micron director who ran Intel: Robert H. Swan) — 0 in all runs.
  - These two overlaps were known to be missing from the graph when the set was written (`ANALYSIS.md`, "How held-out v3 was built"); the fallback to text did not recover them.
  - H3-46 (Lam Research's newest director: Anirudh Devgan) — 0.5, 0, 0. His name is in the extracted leadership data, so here the lookup failed, not the extraction.
  - H3-12 (Micron's legal chief) and H3-20 (Applied Materials' chief accounting officer) — fell back to the baseline.
- **A wrong name from the graph:** H3-16 answers "Timothy J. Hill" as Applied Materials' CFO, cited to the knowledge graph. The reference is Brice Hill; the extracted leadership data contains both names, so this is an extraction error in the graph.
- **Company identification still fails on some questions:**
  - H3-02: the "San Diego-based chip company" was answered with Applied Materials' segments.
  - H3-03: Texas Instruments' 1930 origin was attributed to Qualcomm; A got this right in two runs.
  - H3-09: wrong person in every run.
  - H3-05: asked for clarification where the answer was determinable.
- **Regressions against A** (D lower by 0.3 or more on average):
  - H3-03 (above).
  - H3-17: D gives both of Akash Palkhiwala's titles without the dates and was graded partial; A was graded correct.
  - H3-21: D drifted to executive-pay measures in two runs.
  - H3-30: D's answer is less direct.
  - H3-37, H3-38: chart values misread or the wrong year named in one or two runs.
- **Dense pay-versus-performance charts** (H3-39, H3-40) fail in both systems.

## Hand-check of 20 judge verdicts

Drawn with seed 2026 from the 294 judge-graded A and D records. **Checked by Claude (the assistant), not by a second human reader**, using the judge's own rubric; each verdict and reason is in `results/phase4_handcheck_sample.md` for review.

- **Disagreement rate: 5 of 20 (25%).**
- **All five are one step apart** (correct/partial or partial/incorrect); none is correct against incorrect.
- **Direction:** the judge was too lenient in 4 and too strict in 1.
- **All five are on D answers** (11 of the 20 sampled records are D). With the hand-check verdicts the 11 D records lose 1.5 points in total; the 9 A records are unchanged.
- **Consequence:** the judge may favour D's longer, cited answers slightly. A bias of that size would be comparable to the whole D − A gap, so the gap should not be claimed as an improvement on this evidence. Twenty records are too few to estimate the bias itself.

## Efficiency and stability

| | seed 42 | seed 43 | seed 44 | ablations |
|---|---|---|---|---|
| seconds per question, A (mean) | 5.0 | 5.7 | 8.0 | — |
| seconds per question, D (mean) | 22.8 | 28.4 | 28.5 | B 23.2 · C 24.8 · E 25.9 · F 26.1 |
| LLM calls per question, D | 5.2 | 6.0 | 5.4 | — |
| valid JSON on the first try, D | 100% | 87% | 100% | — |
| valid JSON after retry, D | 100% | 100% | 100% | — |
| generations cut at the token limit | 2 | 32 | 4 | 1 |
| output tokens per second | 52.3 | 48.9 | 37.4 | 41.6 |
| lowest free RAM (GB) | 0.04 | 0.13 | 0.08 | 0.00 |
| errors · answers with looping text | 0 · 0 | 0 · 0 | 0 · 0 | 0 · 0 |

- **Seed 43:** the evidence scorer returned a copy of its JSON schema on the first try 31 times and ran to the token limit. Every retry succeeded, so answers were unaffected; the run was slower.
- **Memory:** the machine ran out of free RAM in every run (16 GB total). This probably explains the lower token rates in the later runs; no run failed.

## Limits of this evaluation

- **n = 50**, with categories of 5 to 12 questions.
- **One model configuration**, local only; no API model was run.
- **One LLM judge** (`qwen2.5:7b`), with a 25% disagreement rate on a 20-record hand-check that was itself done by an AI assistant.
- **Ablations were run once.**
- **RAGAS metrics were not run**; they can be computed later from the saved answers.

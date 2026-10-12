# Tool selection, escalation and cost — held-out v4 (Phase 6 Step 5 runs and ablations)

Computed by `scripts/custom_metrics.py` from the saved records of: `20261012T125746Z_heldout_v4_step5-seed42`, `20261012T131250Z_heldout_v4_step5-seed43`, `20261012T133026Z_heldout_v4_step5-seed44`, `20261012T152026Z_heldout_v4_step5-ablations`.

Where a mode has several runs, a cell is the mean over runs of each run's mean (lowest–highest run); counts are totals over the runs.

## Per mode

| Mode | Runs | Answers | Correctness | Tool-selection accuracy | Sub-questions | Weak first tool | Recovered | Escalation-catch rate | Baseline fallback | Latency, s | Model calls per question |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A vector-only baseline | 3 | 90 | 0.52 (0.50–0.55) | — | — | — | — | — | — | 5.7 (5.2–6.4) | 1.0 |
| B GraphRAG, no escalation | 1 | 30 | 0.70 | 0.80 | 36 | 9 | 0 | 0.00 | 6 | 21.6 | 4.6 |
| C agentic, no vision | 1 | 30 | 0.73 | 0.80 | 36 | 9 | 2 | 0.22 | 5 | 22.8 | 4.8 |
| D full system | 3 | 90 | 0.79 (0.78–0.82) | 0.80 (0.78–0.82) | 108 | 27 | 10 | 0.37 | 11 | 24.1 (20.6–26.6) | 4.9 |
| E full system, no temporal graph | 1 | 30 | 0.78 | 0.78 | 36 | 8 | 2 | 0.25 | 4 | 21.7 | 4.7 |
| F full system, no schema-guided decomposition | 1 | 30 | 0.73 | 0.25 | 41 | 19 | 11 | 0.58 | 4 | 30.5 | 5.8 |

A first tool is weak when its evidence scored below 0.70; it is recovered when the sub-question's final score reached 0.70.

## Escalations by route

| Mode | From → to | Escalations | Reached the threshold | Mean score before → after |
|---|---|---|---|---|
| C | graph → vector | 2 | 0 | 0.28 → 0.45 |
| C | vector → graph | 2 | 2 | 0.45 → 0.78 |
| D | graph → vector | 5 | 1 | 0.27 → 0.55 |
| D | vector → graph | 12 | 9 | 0.54 → 0.71 |
| E | graph → vector | 2 | 1 | 0.28 → 0.61 |
| E | vector → graph | 2 | 1 | 0.62 → 0.53 |
| F | graph → vector | 1 | 0 | 0.10 → 0.28 |
| F | vector → graph | 13 | 11 | 0.48 → 0.72 |
| F | vector → vision | 1 | 0 | 0.28 → 0.10 |

## Correctness by what happened to the evidence

| Mode | Answers whose … | Answers | Mean correctness |
|---|---|---|---|
| B | first tools were all strong | 21 | 0.81 |
| B | weak first tool was recovered | 0 | — |
| B | weak first tool stayed weak | 3 | 0.50 |
| B | answer fell back to the baseline | 6 | 0.42 |
| C | first tools were all strong | 21 | 0.81 |
| C | weak first tool was recovered | 1 | 1.00 |
| C | weak first tool stayed weak | 3 | 0.50 |
| C | answer fell back to the baseline | 5 | 0.50 |
| D | first tools were all strong | 62 | 0.91 |
| D | weak first tool was recovered | 7 | 0.71 |
| D | weak first tool stayed weak | 10 | 0.70 |
| D | answer fell back to the baseline | 11 | 0.27 |
| E | first tools were all strong | 22 | 0.89 |
| E | weak first tool was recovered | 1 | 1.00 |
| E | weak first tool stayed weak | 3 | 0.17 |
| E | answer fell back to the baseline | 4 | 0.62 |
| F | first tools were all strong | 15 | 0.83 |
| F | weak first tool was recovered | 6 | 0.83 |
| F | weak first tool stayed weak | 5 | 0.70 |
| F | answer fell back to the baseline | 4 | 0.25 |

## Correctness by kind of evidence

| Mode | Answer written from | Answers | Mean correctness | Baseline on the same questions and runs |
|---|---|---|---|---|
| B | figures from SEC XBRL | 10 | 0.85 | — |
| B | relationship rows, no figure rows | 8 | 0.69 | — |
| B | filing text only | 6 | 0.75 | — |
| B | no verified claim: the baseline's passages | 6 | 0.42 | — |
| C | figures from SEC XBRL | 10 | 0.85 | — |
| C | relationship rows, no figure rows | 10 | 0.75 | — |
| C | filing text only | 5 | 0.70 | — |
| C | no verified claim: the baseline's passages | 5 | 0.50 | — |
| D | figures from SEC XBRL | 27 | 1.00 | 0.54 |
| D | relationship rows, no figure rows | 35 | 0.80 | 0.56 |
| D | filing text only | 17 | 0.79 | 0.59 |
| D | no verified claim: the baseline's passages | 11 | 0.27 | 0.27 |
| E | figures from SEC XBRL | 9 | 0.89 | — |
| E | relationship rows, no figure rows | 11 | 0.82 | — |
| E | filing text only | 6 | 0.67 | — |
| E | no verified claim: the baseline's passages | 4 | 0.62 | — |
| F | figures from SEC XBRL | 1 | 1.00 | — |
| F | relationship rows, no figure rows | 7 | 0.71 | — |
| F | filing text only | 18 | 0.83 | — |
| F | no verified claim: the baseline's passages | 4 | 0.25 | — |

## First tool chosen

| Mode | First tool chosen (per sub-question) |
|---|---|
| B | graph 23, vector 13 |
| C | graph 23, vector 13 |
| D | graph 69, vector 39 |
| E | graph 23, vector 13 |
| F | vector 39, graph 2 |

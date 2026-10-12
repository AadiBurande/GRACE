# Tool selection, escalation and cost — held-out v3 (Phase 4 runs)

Computed by `scripts/custom_metrics.py` from the saved records of: `20261007T193621Z_heldout_v3_phase4-seed42`, `20261007T200258Z_heldout_v3_phase4-seed43`, `20261007T203456Z_heldout_v3_phase4-seed44`, `20261007T210851Z_heldout_v3_phase4-ablations`.

Where a mode has several runs, a cell is the mean over runs of each run's mean (lowest–highest run); counts are totals over the runs.

## Per mode

| Mode | Runs | Answers | Correctness | Tool-selection accuracy | Sub-questions | Weak first tool | Recovered | Escalation-catch rate | Baseline fallback | Latency, s | Model calls per question |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A vector-only baseline | 3 | 150 | 0.56 (0.52–0.59) | — | — | — | — | — | — | 6.2 (5.0–8.0) | 1.0 |
| B GraphRAG, no escalation | 1 | 50 | 0.61 | 0.67 | 62 | 29 | 0 | 0.00 | 12 | 23.2 | 4.7 |
| C agentic, no vision | 1 | 50 | 0.62 | 0.67 | 62 | 29 | 4 | 0.14 | 9 | 24.8 | 5.1 |
| D full system | 3 | 150 | 0.61 (0.60–0.62) | 0.66 (0.65–0.67) | 193 | 96 | 15 | 0.16 | 30 | 26.6 (22.8–28.5) | 5.6 |
| E full system, no temporal graph | 1 | 50 | 0.60 | 0.68 | 62 | 31 | 5 | 0.16 | 10 | 25.9 | 5.3 |
| F full system, no schema-guided decomposition | 1 | 50 | 0.62 | 0.66 | 64 | 32 | 6 | 0.19 | 10 | 26.1 | 5.4 |

A first tool is weak when its evidence scored below 0.70; it is recovered when the sub-question's final score reached 0.70.

## Escalations by route

| Mode | From → to | Escalations | Reached the threshold | Mean score before → after |
|---|---|---|---|---|
| C | graph → vector | 13 | 4 | 0.22 → 0.47 |
| C | vector → graph | 3 | 0 | 0.39 → 0.10 |
| D | graph → vector | 42 | 10 | 0.23 → 0.47 |
| D | graph → vision | 6 | 1 | 0.10 → 0.39 |
| D | vector → graph | 10 | 0 | 0.38 → 0.10 |
| D | vector → vision | 7 | 4 | 0.45 → 0.56 |
| E | graph → vector | 12 | 3 | 0.23 → 0.49 |
| E | graph → vision | 1 | 0 | 0.10 → 0.62 |
| E | vector → graph | 5 | 0 | 0.35 → 0.21 |
| E | vector → vision | 2 | 2 | 0.28 → 0.78 |
| F | graph → vector | 18 | 3 | 0.25 → 0.43 |
| F | graph → vision | 2 | 1 | 0.10 → 0.44 |
| F | vector → graph | 4 | 0 | 0.36 → 0.10 |
| F | vector → vision | 2 | 2 | 0.36 → 0.78 |

## Correctness by what happened to the evidence

| Mode | Answers whose … | Answers | Mean correctness |
|---|---|---|---|
| B | first tools were all strong | 28 | 0.80 |
| B | weak first tool was recovered | 0 | — |
| B | weak first tool stayed weak | 10 | 0.45 |
| B | answer fell back to the baseline | 12 | 0.29 |
| C | first tools were all strong | 28 | 0.80 |
| C | weak first tool was recovered | 3 | 0.83 |
| C | weak first tool stayed weak | 10 | 0.40 |
| C | answer fell back to the baseline | 9 | 0.22 |
| D | first tools were all strong | 73 | 0.79 |
| D | weak first tool was recovered | 11 | 0.86 |
| D | weak first tool stayed weak | 36 | 0.53 |
| D | answer fell back to the baseline | 30 | 0.18 |
| E | first tools were all strong | 25 | 0.76 |
| E | weak first tool was recovered | 3 | 0.67 |
| E | weak first tool stayed weak | 12 | 0.50 |
| E | answer fell back to the baseline | 10 | 0.30 |
| F | first tools were all strong | 25 | 0.80 |
| F | weak first tool was recovered | 3 | 1.00 |
| F | weak first tool stayed weak | 12 | 0.46 |
| F | answer fell back to the baseline | 10 | 0.25 |

## First tool chosen

| Mode | First tool chosen (per sub-question) |
|---|---|
| B | vector 36, graph 26 |
| C | vector 36, graph 26 |
| D | vector 108, graph 80, vision 5 |
| E | vector 34, graph 24, vision 4 |
| F | vector 30, graph 30, vision 4 |

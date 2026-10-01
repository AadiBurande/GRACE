# Evaluation v2 — analysis (run 20260930T184323Z)

50 questions × 6 modes = 300 runs, 0 errors, 2026-10-01 00:13–04:34 IST. Same models as v1 (Qwen2.5-7B for system and judge, nomic-embed-text), same eval set.

**Changes since v1** (see `../20260930T130405Z_evaluation/ANALYSIS.md`):
- coverage-aware schema grounding;
- person-anchored and joined/left leadership templates;
- follow-up sub-questions take their company from the prior finding;
- graph fixes (still-named executives stay open; staff officers are not directors);
- vector tool: manifest document IDs, per-company queries, sentence-widened hits;
- index re-embedded with nomic task prefixes (`graphrag_chunks_v2`);
- year-aware 10-K selection;
- the Preamble exclusion removed;
- vision enabled (129 charts, Qwen2.5-VL-3B).

## Results by mode, v1 → v2

| Mode | Correctness v1 | **Correctness v2** | Strict v2 | Key-term recall v2 | Faithfulness | Answer rel. | Context prec. | Tool acc. v1 → v2 | Esc.-catch v1 → v2 | Latency v2 |
|---|---|---|---|---|---|---|---|---|---|---|
| A vector-only baseline | 0.72 | 0.68 | 0.58 | 0.65 | 0.629 | 0.728 | 0.430 | — | — | 4.0 s |
| B no escalation | 0.42 | 0.70 | 0.58 | 0.63 | 0.644 | 0.829 | 0.558 | 0.47 → 0.68 | — | 33.6 s |
| C no vision | 0.60 | 0.73 | 0.62 | 0.64 | 0.634 | 0.827 | 0.501 | 0.45 → 0.68 | 0.17 → 0.09 | 40.5 s |
| **D full system** | 0.59 | **0.74** | 0.64 | 0.65 | 0.620 | 0.829 | 0.541 | 0.46 → 0.68 | 0.15 → 0.21 | 44.2 s |
| E no temporal graph | 0.56 | 0.60 | 0.50 | 0.59 | 0.547 | 0.827 | 0.572 | 0.46 → 0.68 | 0.15 → 0.20 | 42.0 s |
| F no schema grounding | 0.60 | 0.69 | 0.60 | 0.64 | 0.647 | 0.837 | 0.579 | 0.64 → 0.64 | 0.19 → 0.38 | 36.7 s |

Paired, per question, D against each mode (better / worse / tied): A 15/11/24 · B 5/2/43 · C 2/1/47 · **E 10/0/40** · F 7/5/38.

## Correctness by category (v2)

| Category (n) | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| chart_interpretation (6) | 0.83 | 0.58 | 0.67 | 0.67 | 0.67 | 0.92 |
| cross_company (6) | 0.83 | 0.75 | 0.83 | 0.83 | 0.50 | 0.67 |
| direct_factual (6) | 0.67 | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 |
| financial_metric (7) | 0.64 | 0.50 | 0.50 | 0.57 | 0.50 | 0.29 |
| mixed_text_graph (7) | 0.71 | 0.86 | 0.79 | 0.79 | 0.64 | 0.86 |
| mixed_text_visual (5) | 0.70 | 0.60 | 0.60 | 0.60 | 0.40 | 0.70 |
| multi_hop_graph (6) | 0.67 | 0.92 | 1.00 | 1.00 | 1.00 | 0.83 |
| temporal (7) | 0.43 | 0.57 | 0.64 | 0.64 | 0.29 | 0.50 |

## Findings

1. **The full system now beats the vector-only baseline: 0.74 vs 0.68** (v1: 0.59 vs 0.72). Paired, D is better on 15 questions and worse on 11. The gains are concentrated where structure matters: multi-hop 1.00 vs 0.67, temporal 0.64 vs 0.43, mixed text+graph 0.79 vs 0.71. The baseline still wins on financial metrics and charts, which are text-heavy.
2. **Contribution #3 (temporal graph) is the clearest effect: D vs E = 0.74 vs 0.60, better on 10 questions and worse on none.** Temporal questions score 0.64 vs 0.29 and cross-company board questions 0.83 vs 0.50.
3. **Contribution #1 (schema grounding) now helps: D vs F = 0.74 vs 0.69** (better on 7, worse on 5), with tool-selection accuracy 0.68 vs 0.64. In v1 it hurt, because grounding trusted relationship types with almost no data. Coverage-aware grounding reversed that. Without the schema (F), the planner sends more to the graph (43 vs 36 first calls), and financial questions drop to 0.29.
4. **Contribution #2 (escalation) is now small: D vs B = 0.74 vs 0.70** (5/2), down from +0.17 in v1. Routing is now mostly right the first time, so there is less to recover. The catch rate rose to 0.21. Vector→graph escalations never recovered anything (32 attempts, 0 recovered), because text questions have no graph answer. Graph→vision recovered 5 of 32, but mostly for questions that were not chart questions. These are wasted calls; see the next steps.
5. **Vision adds almost nothing: D vs C = 0.74 vs 0.73.** The decomposer never chose vision as the *first* tool. Charts were reached only through escalation, and the chart questions ask about index names that the filing text also states. F's 0.92 on charts comes from its sub-questions staying close to the original wording.
6. **Latency:** the agent takes about 40 s per question vs 4 s for the baseline.

## Remaining failures in D (16 not fully correct)
- **Topic leak from the decomposition prompt (EV-33, EV-35):** chart questions were rewritten into the prompt example's supply-chain sub-questions. **Fixed after the run**: a topic-leak guard drops sub-questions sharing no content word with the user's question. Replayed on all 50 v2 decompositions, it fires only on those 4 leaked sub-questions.
- **Revenue for AMD, Micron and KLA (EV-19, 21, 23, 47, 48):** the right filing is searched, but the revenue sentence isn't in the top chunks. Numeric tables embed poorly.
- **Auditor questions (EV-06, 16, 17, 32, 45):** the auditor's name sits in the report signature ("/s/ KPMG LLP"), which dense retrieval rarely surfaces.
- **The judge is not fully reliable.** EV-40 was marked partial for listing *more* foundries than the reference. Hand-check a sample before reporting.

## Suggested next steps (not run)
1. Re-run mode D, or all modes, with the topic-leak guard; it should recover EV-33 and EV-35.
2. Skip graph as an escalation target when grounding found no covered graph relationship. That saves about 30 wasted calls per 50 questions, roughly 10 s each.
3. Hybrid retrieval (BM25 plus dense) for numeric and name lookups: revenue figures and auditor names.
4. Route chart-image questions ("what does the graph show", "where does the line end") to vision first.

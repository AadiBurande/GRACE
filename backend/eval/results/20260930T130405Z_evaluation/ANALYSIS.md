# Evaluation v1 — analysis (run 20260930T130405Z)

50 questions × 6 modes = 300 runs, 0 errors. Local Qwen2.5-7B (judge and system), nomic-embed-text.
Code state: before the R4 fixes, before vision (no chart assets existed, so C ≡ D by construction).

## Results by mode

| Mode | Correctness (judge, partial = 0.5) | Strictly correct | Key-term recall | Faithfulness | Answer rel. | Context prec. | Tool acc. | Esc.-catch | Latency (mean) |
|---|---|---|---|---|---|---|---|---|---|
| A vector-only baseline | **0.72** | 0.58 | 0.65 | 0.688 | 0.782 | 0.471 | — | — | 4.1 s |
| B no escalation | 0.42 | 0.28 | 0.45 | 0.623 | 0.700 | 0.603 | 0.47 | 0.00 | 26.0 s |
| C no vision | 0.60 | 0.50 | 0.63 | 0.575 | 0.814 | 0.511 | 0.45 | 0.17 | 40.7 s |
| D full system | 0.59 | 0.48 | 0.62 | 0.573 | 0.813 | 0.499 | 0.46 | 0.15 | 41.3 s |
| E no temporal graph | 0.56 | 0.48 | 0.64 | 0.585 | 0.811 | 0.506 | 0.46 | 0.15 | 33.4 s |
| F no schema grounding | 0.60 | 0.52 | 0.62 | 0.552 | 0.797 | 0.468 | **0.64** | 0.19 | 40.7 s |

Paired, per question (judge score): D beats B on 15 and loses on 5; D beats A on 8 and loses on 15; D vs E: 6 and 7; D vs F: 2 and 3; D vs C: 1 and 1.

## Correctness by category

| Category (n) | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| chart_interpretation (6) | 0.67 | 0.75 | 0.83 | 0.83 | 0.83 | 0.83 |
| cross_company (6) | 0.75 | 0.50 | 0.67 | 0.67 | 0.58 | 0.67 |
| direct_factual (6) | 0.83 | 0.67 | 0.83 | 0.83 | 0.83 | 0.83 |
| financial_metric (7) | 0.71 | 0.00 | 0.43 | 0.43 | 0.21 | 0.29 |
| mixed_text_graph (7) | 0.79 | 0.57 | 0.57 | 0.57 | 0.71 | 0.71 |
| mixed_text_visual (5) | 0.60 | 0.60 | 0.50 | 0.60 | 0.70 | 0.50 |
| multi_hop_graph (6) | 0.50 | 0.17 | 0.25 | 0.08 | 0.25 | 0.25 |
| temporal (7) | 0.86 | 0.21 | 0.71 | **0.71** | **0.43** | 0.71 |

## What the numbers say

1. **The agent underperforms the vector-only baseline (0.59 vs 0.72).** The traces explain it: decomposition sent the graph 60 of 76 first calls. Auditor, revenue and foundry questions went to the graph because `AUDITED_BY`, `REPORTED_REVENUE` and `SUPPLIES` exist in the schema. But that data comes from an early generic extraction covering only NVIDIA, AMD and Intel, attached to non-canonical nodes, and it is noisy. So the graph returned nothing, and the answer depended on escalation.
2. **Escalation works as a safety net (Contribution #2): B → D is +0.17** (15 questions better, 5 worse). With no escalation, financial-metric questions score 0.00. The catch rate is low (8 of 52 weak first calls recovered to ≥ 0.70), because the fallback text evidence was itself often rated "partial".
3. **Temporal versioning helps on temporal questions (Contribution #3): D 0.71 vs E 0.43.** Overall the difference is small (0.59 vs 0.56), as expected since only 7 questions are temporal.
4. **Schema grounding did not help in v1 (Contribution #1): F ≈ D, and F has *higher* tool-selection accuracy (0.64 vs 0.46).** Grounding trusted relationship types that exist in the schema but hold data for only 3 companies; it had no notion of coverage.
5. **Multi-hop graph questions fail in every mode** ("the CFO of the company led by Timothy Archer"). The graph held the answer, but generated Cypher could not anchor on a person.
6. **Vision:** not measurable in v1 (no charts). The chart questions scored well from the filing text.
7. **The judge makes mistakes.** EV-14 ("Do AMD and Intel share board members?") answered "no overlap", which is correct, and was marked incorrect. Report key-term recall alongside the judge, and hand-check a sample of verdicts.

## Fixes made after v1 (unit-tested; 313 tests pass)

| Problem | Fix |
|---|---|
| Routing to relationships with no data for the asked company | The schema now carries **coverage** (relationship → tickers with data). Grounding keeps a graph sub-question only if the relationship it needs covers every named company; topics with no graph relationship go to text. |
| Person-anchored multi-hop | Templates for "company led by / whose CFO is / where X is CFO / does X lead". Tested live: Archer→Bettinger, Kress→Huang, Mehrotra→Micron, Spears→Hock Tan. |
| Follow-up sub-question with no company | The graph template takes the company from the prior finding. |
| "CEOs" / "co-CEOs" missed the template | Regex fixed. |
| Empty overlap scored 0.1 | The overlap template always returns one row: shared list, count, and both board sizes. |
| "Joined" / "no longer on the board" | Templates over `valid_from` after the first snapshot, and over closed edges. |
| AMD CFO Jean Hu closed by an extraction miss | The replay keeps an executive open while the new 10-K still names them next to an officer title (signature page). |
| General Counsel extracted as a director | Staff-officer-only titles are not board seats. |
| Vector tool: hard-coded document IDs, first company only, parent expansion a no-op | Manifest document IDs; one query per company named; hits widened to sentence boundaries from on-disk parents. |
| Evaluation harness never connected Chroma for agent-only runs | Fixed. v1 was unaffected, because mode A ran first and connected it. |
| Vision | 129 charts extracted; Qwen2.5-VL-3B reads them (see below). |

Smoke test of the fixed system (mode D, 8 v1 failures): EV-07 (Jean Hu) and EV-28 (McClure) are now correct, and routing is right on all 8. Still wrong: EV-06, EV-20, EV-34 and EV-43, which are **text-retrieval quality** problems (next section), plus EV-14, a judge error.

## Remaining weaknesses (candidates before v2)
- **Retrieval quality.** Embeddings were created without nomic-embed-text's `search_document:` / `search_query:` prefixes. Similarities are flat (0.64–0.70 for relevant and irrelevant chunks alike). The fix is a re-embed (~20k chunks).
- **Year awareness.** "Intel's revenue in 2025" retrieves the 10-K *filed* in 2025 (fiscal 2024 figures).
- **Section labels are coarse and often wrong** (MD&A tables labelled "Corporate Governance"), so section boosting can't work.
- **Vision reading accuracy** (Qwen2.5-VL-3B, 3 charts checked by eye). Chart selection was right 3/3. Series names were right. Final values: the dominant line was right; overlapping lower lines were often misread (e.g. NVIDIA's S&P 500 line read as $150, actual ≈ $205). Dense pay-versus-performance charts were misread. These now score below the threshold, so escalation adds the proxy's text table.

# Held-out evaluation — analysis (run 20261001T210440Z)

25 held-out questions (`backend/data/evaluation/heldout_set.json`) × modes A (vector-only baseline) and D (full system), 0 errors.

**Code state:** after the generalisation fixes of 2026-10-02:
- company resolution;
- filing-language query expansion;
- escalation gated by what each tool can answer;
- single-company evidence filter;
- partial-answer lead;
- name merges.

The set was written after those fixes and never used to tune them.

## Results

| Mode | Correctness (partial = 0.5) | Strictly correct | Key-term recall | Faithfulness | Context precision | Latency (mean) |
|---|---|---|---|---|---|---|
| A vector-only baseline | **0.70** | 0.64 | 0.68 | 0.817 | 0.515 | 3.0 s |
| D full system | 0.68 | 0.56 | 0.62 | 0.684 | 0.563 | 23.3 s |

Paired by question, D is better on 5, worse on 8 and tied on 12.

| Category (n) | A | D |
|---|---|---|
| cross_company (4) | 0.38 | **1.00** |
| temporal (3) | 0.67 | **1.00** |
| direct_factual: paraphrased leadership (4) | 0.63 | 0.50 |
| implicit_company (6) | 0.75 | 0.58 |
| strategy_narrative (6) | 0.83 | 0.58 |
| chart_interpretation (2) | 1.00 | 0.50 |

## Findings
1. **On new wording, the full system is level with the baseline overall (0.68 vs 0.70), not better.** On the eval set it was ahead (v2: 0.74 vs 0.68). Part of that eval-set lead came from fixes made while looking at eval-set questions.
2. **The graph contributions generalise.** Cross-company questions score 1.00 vs 0.38, including the AMD and Lam Research shared director found through the name fix. Temporal questions score 1.00 vs 0.67. These are the paper's claims, and they hold on unseen wording.
3. **Company resolution is unreliable with a 7B model.**
   - Of 5 resolvable "the company" questions, 2 were resolved correctly (NVIDIA from "invented the GPU", Micron from "DRAM, NAND and NOR"), 2 wrongly ("headquartered in Dallas" → Lam Research instead of TI; the AI-boom question → AMD) and 1 as unclear (KLA from Milpitas was listed first among the candidates).
   - The AI-boom question resolved to NVIDIA in the live tests but to AMD in this run: the model's pick is not stable from run to run.
   - The clarification path works: HO-06, which is genuinely ambiguous, was not guessed.
4. **Paraphrased leadership fails on vocabulary.** "Who runs Qualcomm's finances?" and "the finance chief at Texas Instruments" don't map to CFO, so the template returns the CEO or nothing.
5. **The baseline is stronger on plain text questions.**
   - Strategy (narrative) questions: 0.83 vs 0.58. Charts answered from text: 1.00 vs 0.50.
   - The agent's answers are often judged partial: they hedge ("Partial answer —"), add details the reference doesn't have, or list one benchmark of two.
   - The baseline puts the top-8 chunks straight into one answer.
6. **The re-search escalation recovered nothing:** 8 vector→vector attempts, 0 reached the threshold. Graph→vector recovered 4 of 4.

## Implications
- For the paper, report the held-out result next to the eval-set result: the graph-backed contributions (#1 coverage-grounded routing for leadership, #3 temporal) generalise, while the text path does not beat a simple baseline.
- Candidate general fixes, to be judged on a **fresh** held-out set, because this one has now been looked at:
  - role synonyms for leadership templates (finance chief / treasurer / "runs finances" → CFO; "heads" / "runs" → CEO);
  - self-consistency for company resolution (several samples; accept only a stable majority, otherwise clarify);
  - for single-company text questions, fall back to the baseline's direct top-k answer when the agent's evidence scores low;
  - drop the vector→vector re-search, which recovered nothing.

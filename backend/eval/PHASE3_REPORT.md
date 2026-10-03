# Phase 3 — fixes on the old eval sets: results

2026-10-03. All fixes were developed and measured on the **old** sets only: the 50-question eval set and the 25-question held-out set v1. The frozen held-out set v3 was neither used nor opened; its SHA-256 still matches `ANALYSIS.md` (`010032f5…2a642641`).

## Method

- **Configuration**, the Phase 2 choice, fixed:
  - `qwen3.5:4b` for planning, routing, answers and charts;
  - `embeddinggemma` over `graphrag_chunks_embgemma`;
  - `bge-reranker-v2-m3` on the GPU, 20 → 8 candidates;
  - judge `qwen2.5:7b` for every run.
- **Before / after**, with the same configuration, the same question sets, modes A (baseline) and D (GRACE), no RAGAS:

  | | Commit | Runs (`backend/eval/results/`) |
  |---|---|---|
  | before (no Phase 3 fix) | `8987cc6` | `20261002T191215Z_evaluation_phase3-before`, `20261002T193355Z_heldout_phase3-before` |
  | after (all Phase 3 fixes) | `15e4c8b` | `20261002T200231Z_evaluation_phase3-after`, `20261002T202615Z_heldout_phase3-after` |

- **Generated tables:**
  - `phase3_eval_comparison.md` and `phase3_heldout_comparison.md` (`scripts/compare_runs.py --by-category --changes D`);
  - `phase3_fallback_variants.txt` (`scripts/estimate_fallback_variants.py`).
- **Noise level:** mode A's code did not change between the runs, yet 5 of 50 (eval) and 5 of 25 (held-out v1) of its verdicts changed; only 22 of 50 of its answers were word-for-word the same. Generation and judging vary run to run, so single-question changes need reading, not just counting. That is done below.

## Results

| Set (n) | A before | D before | A after | **D after** | D key-term recall before → after | D median s/question before → after |
|---|---|---|---|---|---|---|
| eval (50) | 0.73 | 0.80 | 0.76 | **0.83** | 0.90 → 0.88 | 21.7 → 20.3 |
| held-out v1 (25) | 0.76 | 0.86 | 0.74 | **0.92** | 0.86 → 0.86 | 18.1 → 21.5 |
| both (75) | 0.74 | 0.82 | 0.75 | **0.86** | | |

**Per category, eval set** (D before → after; A after for reference):

| Category | n | D before | D after | A after |
|---|---|---|---|---|
| chart interpretation | 6 | 0.75 | **0.92** | 0.92 |
| cross-company | 6 | 0.75 | 0.75 | 0.75 |
| direct factual | 6 | 1.00 | 1.00 | 0.83 |
| financial metric | 7 | 0.93 | 0.93 | 0.86 |
| text + graph | 7 | 0.79 | **0.86** | 0.57 |
| text + chart | 5 | 1.00 | 0.90 | 0.60 |
| multi-hop graph | 6 | 0.83 | **0.92** | 0.92 |
| temporal | 7 | 0.43 | 0.43 | 0.64 |

**Per category, held-out v1:**

| Category | n | D before | D after | A after |
|---|---|---|---|---|
| chart interpretation | 2 | 1.00 | 1.00 | 1.00 |
| cross-company | 4 | 0.88 | 0.75 | 0.50 |
| direct factual (incl. reworded roles) | 4 | 0.75 | **1.00** | 0.88 |
| company not named | 6 | 0.83 | 0.83 | 0.75 |
| strategy / narrative | 6 | 1.00 | 1.00 | 0.83 |
| temporal | 3 | 0.67 | **1.00** | 0.50 |

Small categories are noisy: one question moves a category of 4 by 0.25.

### Every changed D verdict, read and classified

**Eval set: 9 improved, 7 regressed.**

| | Questions | Why |
|---|---|---|
| Improved by a fix | EV-31 | direct answer: names the director, no hedging or "Not found" (before: correct name, then "the evidence does not contain…") |
| | EV-38, EV-14 | baseline fallback (GRACE had verified no claim) |
| | EV-11, EV-22, EV-42 | likely the direct-answer instructions (no foreign-company detail; answer first); could also be variation |
| Improved, variation | EV-16, EV-28, EV-43 | no code path changed for these |
| **Regressed by a fix** | **EV-27** | the role lookup now goes to the graph, which dates the interim co-CEOs by the filings that reported them (2025-01-31 → 03-27). The answer stated those as service dates; the judge marked the right names "incorrect: dates" |
| Regressed, judge error | EV-13 | same answer as before ("no overlap", both board lists), judged correct before and incorrect now |
| Regressed, variation | EV-08, EV-24, EV-30, EV-39, EV-50 | one part of a two-part answer missing or reworded this time (decomposition/synthesis variance; no code path changed) |

**Held-out v1: 4 improved, 2 regressed.**

| | Questions | Why |
|---|---|---|
| Improved by a fix | HO-03 | company identified from its 10-K cover page (Dallas → Texas Instruments) |
| | HO-13 | role wording: "Who runs Qualcomm's finances?" → Akash Palkhiwala (CFO); before, the model's rewrite asked for the CEO |
| | HO-22 | the role lookup goes to the graph: "since March 2025" |
| Improved, variation | HO-20 | |
| **Regressed by design** | **HO-01** | "the company … dominant supplier for data centers" now asks which company is meant (the data-grounded rule), where the old model-pick happened to say NVIDIA |
| Regressed, variation | HO-17 | split into two board lists instead of the overlap query this time; the overlap template itself is unchanged |

## The five fixes

### 1. Baseline fallback — implemented as two switches, set from measurements

| Variant | Measured on the "before" runs (GRACE vs baseline on the questions it covers) | Measured on the "after" runs (D overall with / without it) | Setting |
|---|---|---|---|
| Text question about one named company → baseline | 19 questions: GRACE 0.97, baseline 0.87 | eval 0.82 vs 0.83, held-out 0.86 vs 0.92 | `BASELINE_FOR_PLAIN_TEXT=false` |
| Every sub-question below the confidence threshold → baseline | 11 questions: GRACE 0.64, baseline 0.55 | eval 0.81, held-out 0.88 (both lower) | not used |
| **GRACE verified no claim → baseline** | 4 questions: GRACE 0.25, baseline 0.75 | used on 4 eval questions (EV-14, EV-38 improved) | **`BASELINE_ON_WEAK_EVIDENCE=true`** |

- **This deviates from the plan as written.** The plan asked for plain single-company text questions to always go to the baseline. With the new model, GRACE already beats the baseline on exactly those questions, so routing them away lowers accuracy. The behaviour is implemented and tested, and one setting turns it on.
- The "evidence score is low" trigger is interpreted as **"GRACE could not verify any claim"**. The 4B model's confidence scores are too pessimistic to be used as the trigger.
- Fallback answers are logged as their own path: `answer_path = baseline_fallback`, with the reason, in the trace, the API state and every evaluation record.

### 2. Re-search removed; graph → text escalation kept

| Escalations (D, eval set) | before | after |
|---|---|---|
| vector → vector re-search | 14 | **0** |
| graph → vector | 4 | 2 |

### 3. Company identification from data

- **The model only extracts what the question states:** a headquarters city or state, a person, short descriptive phrases. Anything not in the question, including any company name, is dropped.
- **Matching uses Company attributes in the graph, each with provenance** (`scripts/build_company_attributes.py`):
  - the headquarters, parsed from each 10-K cover page — all 10 correct, each with its chunk and quote;
  - the industry and products, extracted from the business-overview passages and kept only if their words appear there;
  - the profile.
- **Descriptions are scored by the reranker as one statement**, against each company's attributes and its filing passages.
- **Zero or several matches →** the answer asks which company is meant.

| Question (old held-out v1) | before (model pick) | after (data) |
|---|---|---|
| HO-01 "…dominant supplier for data centers" | NVIDIA (correct) | asks which company (several fit) |
| HO-02 "the company that invented the GPU" | correct | NVIDIA — its proxy: "The Company's invention of the GPU in 1999…" |
| HO-03 "headquartered in Dallas" | incorrect | Texas Instruments — 10-K cover page |
| HO-04 "makes DRAM, NAND and NOR memory" | correct | Micron (0.90 vs ≤ 0.04 for others) |
| HO-05 "headquartered in Milpitas, California" | correct | KLA — 10-K cover page |
| HO-06 export controls (ambiguous by design) | correct (asked) | asks which company |

### 4. Role wording

- **Matching:** a synonym list per role, then embedding similarity to one description per role, with "not a role" descriptions (auditors, customers, competitors, suppliers) competing.
- **Thresholds** were calibrated on the old sets: similarity ≥ 0.50 and margin ≥ 0.04.
- **New title filters:** General Counsel ("counsel" or "legal"), COO, CTO, and board chair (excluding committee chairs).
- **A single-part role lookup stays whole on the graph, worded as asked.** The model's rewrite had turned "Who runs Qualcomm's finances?" into "Who is the CEO of Qualcomm?".
- **Result:** HO-13…16 are all correct after; HO-13 was incorrect before.

### 5. Direct answers

| D answers, eval set | before | after |
|---|---|---|
| "Partial answer —" lead | 5 | 2 |
| "Not found" lines | 4 | 2 |
| "not enough evidence" answers | 2 | 0 |

"Partial answer" now appears only when a part of the question is genuinely unanswered. The summary must start with the answer and add nothing that wasn't asked.

## Known problems and proposed next fixes (not done in this phase)

1. **Graph dates read as service dates** (EV-27). Leadership edges are dated by filings (`valid_from`/`valid_to`), not appointments. Proposal: present them as "reported in filings from … to …" in the evidence text and the synthesis instructions.
2. **Temporal category stays at 0.43 on the eval set** (A 0.64). The causes are answer interpretation (EV-30 "does not state the 2026 CEO" although the graph edge is current) and a retrieval miss (EV-28).
3. **Run-to-run variance.** About 10–20% of verdicts change with no code change. Proposals for Phase 4:
   - set temperature 0 for answering during evaluation;
   - report key-term recall alongside the judge;
   - hand-check verdicts, as the plan already requires (20 verdicts).
4. **Overlap questions sometimes split** (HO-17). Two named companies plus an overlap cue could always be kept as one graph lookup, like the role lookup.

## Follow-up (2026-10-03): three fixes, scoring rule, sampling

Decisions taken after the report above: plain-question routing stays **off**; the fallback when GRACE verified nothing stays **on**; three further fixes; temperature 0. Everything below was developed and checked on the old sets only. Held-out v3 was not opened (hash unchanged).

### What was changed

1. **Graph dates are worded as filing dates.**
   - Evidence rows now read `reported_in_filings: from 2025-01-31 to 2025-03-27`, followed by `status: current` or `status: earlier`.
   - The answer prompts forbid "served from … to …" and forbid inventing dates.
   - A summary containing a date or figure that is not in the verified claims is replaced by the claims themselves. The first version of the instruction made the model add "reported in filings from 2023 to 2024", years found nowhere in the evidence.
   - The UI label and the docs (README, `ANALYSIS.md`, assumptions, paper draft) use the same wording.
2. **Board-overlap questions about two companies are always one graph lookup.**
3. **Temperature 0 was tried and replaced.** With thinking mode off, greedy decoding still cut outputs off:

   | Run | Model calls cut at the 512-token limit | Failed decompositions |
   |---|---|---|
   | four earlier runs, temperature 0.1 (from their logs) | 0 of 904 | 0 |
   | check run, temperature 0, eval set | 3 of 291 | 2 (a retry repeats the same output) |

   As agreed for that case, the answer model now uses **Qwen's recommended sampling for Qwen3.5 without thinking, with a fixed seed**: temperature 0.7, top_p 0.8, top_k 20, min_p 0, presence_penalty 1.5, repetition_penalty 1.0, seed 42. The judge stays at temperature 0. No looping text was found in any run.
4. **Scoring rule for clarification requests**, written into `ANALYSIS.md` and committed before any held-out run. A clarification request is correct only if the reference marks the question ambiguous; it is applied by rule, and clarification requests are counted separately.
5. **`ANALYSIS.md` now records the exact configuration** (models and sizes, embedding model, reranker, thinking off, context sizes, sampling) and the Phase 4 protocol.

### Check on the old sets

| Run (all with the fixed judge) | Commit | eval A | eval D | held-out v1 A | held-out v1 D |
|---|---|---|---|---|---|
| "after" (Phase 3 fixes, temperature 0.1) | `15e4c8b` | 0.76 | 0.83 | 0.74 | 0.92 |
| check, temperature 0 (three fixes) | `2c10606` | 0.77 | 0.89 | 0.76 | 0.88 |
| **check 2, Qwen's sampling + seed 42 (three fixes)** | `8d25343` | 0.73 | **0.89** | 0.82 | **0.90** |

Both sets together (75 questions): D 0.86 → **0.89**, A 0.75 → 0.76. Tables: `results/phase3_followup_eval_comparison.md` and `results/phase3_followup_heldout_comparison.md`.

**Per category, D, "after" → check 2:**

| Eval set | n | before → after | | Held-out v1 | n | before → after |
|---|---|---|---|---|---|---|
| cross-company | 6 | 0.75 → **0.92** | | cross-company | 4 | 0.75 → **1.00** |
| temporal | 7 | 0.43 → **0.79** | | temporal | 3 | 1.00 → 0.67 |
| financial metric | 7 | 0.93 → 1.00 | | strategy / narrative | 6 | 1.00 → 0.92 |
| text + graph | 7 | 0.86 → 0.93 | | company not named | 6 | 0.83 → 0.83 |
| multi-hop graph | 6 | 0.92 → 0.75 | | direct factual | 4 | 1.00 → 1.00 |
| text + chart | 5 | 0.90 → 0.80 | | charts | 2 | 1.00 → 1.00 |
| charts | 6 | 0.92 → 0.92 | | | | |
| direct factual | 6 | 1.00 → 1.00 | | | | |

**Changed D verdicts, "after" → check 2:** eval 8 improved and 4 regressed; held-out v1 1 improved and 2 regressed.

- **Fixed by the three fixes:** EV-13 and HO-17 (board overlap); EV-27 (interim co-CEOs, no service dates); EV-26 (incorrect → partial).
- **Also improved:** EV-29, EV-30, EV-43, EV-08, EV-24.
- **Regressed, and then fixed:** EV-07. Its decomposition was cut off and "repaired" into the sub-question "Who is the CEO of Lisa Su?". See the robustness fixes below.
- **Regressed, not caused by the fixes** (retrieval or routing misses on questions the fixes do not touch):
  - EV-11 — the CFO half was missing;
  - EV-28 — the new AMD director was not retrieved;
  - EV-46 — the chart half was not found;
  - HO-11 — risk text instead of the segment description;
  - HO-22 — "Since when has Lip-Bu Tan been Intel's CEO?" went to text search only and gave no date, in both check runs.

**Clarification requests** (reported separately, as the rule requires): none in mode A; 2 in mode D, both on held-out v1 — HO-06, whose reference is marked ambiguous (correct by rule), and HO-01 (wrong by rule).

**Truncated or looping output in check 2:** no looping text; 0 failed JSON of 345 structured calls; 5 generations cut at the token limit — 3 baseline answers at their 400-token cap and 2 GRACE calls.

### Robustness fixes found by the check (after check 2; verified on the affected questions)

Sampling with a fixed seed exposed three weaknesses in rare failure paths:

1. **A retry with the same seed repeats the failed output.** Each retry now uses seed 42 + its attempt number: it can differ, and stays repeatable.
2. **A decomposition cut off at the token limit is retried, not repaired.** If it is cut off twice, the question is used whole and routed by the same schema rules.
3. **A person-anchored lookup is kept whole** even when the model returns a single wrong sub-question.

Verified with unit tests and a targeted run (`*_phase3-robustness`, 8 questions): EV-07 is correct again — the first decomposition was cut off, and the retry succeeded. EV-07…EV-12 are all correct; EV-49 and EV-50 are unchanged. These three fixes act only when a call fails or is cut off, so the other check 2 answers are unaffected. They were not re-run on the full sets.

### Open points for Phase 4

1. **Seeds for the three runs.** With one fixed seed, three runs of the same mode repeat nearly the same answers, so the range would understate run-to-run variation. Proposal: seeds 42, 43 and 44, written into `ANALYSIS.md` before the run.
2. **"Since when …" role questions** (HO-22) are not reliably sent to the graph. The graph could answer with a filing date ("reported in filings from 2025-03-27"), while the filing text has the exact appointment date. Left as is.
3. **The loader for held-out v3** (its field names differ from the old sets) is still to be written; it will be tested on the file's schema only.

## Code and tests

- **New:**
  - `app/tools/role_wording.py`;
  - `scripts/build_company_attributes.py` and `data/metadata/company_attributes.json`;
  - `scripts/estimate_fallback_variants.py`;
  - `app/vector/rerank_server.py` and `scripts/serve_reranker.py`, from the configuration step.
- **Changed:**
  - `app/tools/company_resolver.py` (rewritten), `app/tools/leadership_query.py`;
  - `app/agents/orchestrator.py` (baseline node, no re-search), `app/agents/decomposition.py`, `app/agents/synthesis.py`;
  - `app/models/retrieval.py` (`answer_path`), `app/evaluation/runner.py`, `app/config/settings.py`, `scripts/compare_runs.py`.
- **Tests:** 470 backend unit tests and 33 frontend tests pass after the follow-up (435 at the Phase 3 report; Phase 2 ended at 380).

## Decisions for you

1. **Plain-text routing:** keep it off (recommended; it measured worse in both runs), or turn it on as originally planned?
2. **Before Phase 4,** make the small fixes above (graph date wording, overlap questions kept whole, temperature 0 for evaluation), or go to Phase 4 as is?

# GRACE evaluation — analysis log

Run-by-run analyses live next to their results (`backend/eval/results/<run>/ANALYSIS.md`). This file records the evaluation sets, the frozen held-out set, and the cross-run conclusions.

## Evaluation sets

| Set | File | Items | Role |
|---|---|---|---|
| Eval set | `backend/data/evaluation/eval_set.json` | 50 | Development set; fixes were made while looking at it |
| Held-out v1 | `backend/data/evaluation/heldout_set.json` | 25 | Written 2026-10-02 after the generalisation fixes. Inspected after its run (D 0.68 vs A 0.70), so it now counts as development data |
| **Held-out v3** | `backend/eval/heldout_v3.jsonl` | 50 | **Frozen.** The only set used for the final comparison (Phase 4) |

## Fixed configuration (chosen in Phase 2, used for every later run)

Recorded here so the final comparison names its exact models. Every run also logs them itself in `model_config.json`; evidence for the choice is in `PHASE2_REPORT.md`.

| Role | Model | Details |
|---|---|---|
| LLM (planning, routing, scoring, Cypher, answers) | `qwen3.5:4b` via Ollama | 4.7B parameters, Q4_K_M (GGUF); context 8192 tokens; **thinking mode off**; runs fully on the GPU |
| Vision (charts) | `qwen3.5:4b` (the same loaded model) | context 8192 tokens; thinking off |
| Embeddings | `embeddinggemma` via Ollama | 307.58M parameters, BF16; context 2048 tokens; query prefix `task: search result \| query: `, document prefix `title: none \| text: `; index `graphrag_chunks_embgemma` (18 776 chunks) |
| Reranker | `BAAI/bge-reranker-v2-m3` | Q8_0 GGUF (`gpustack/bge-reranker-v2-m3-GGUF`) on the GPU behind Ollama's bundled `llama-server --rerank`; top 20 candidates → top 8; the same for baseline A and GRACE |
| Judge (evaluation only) | `qwen2.5:7b` via Ollama | 7.6B parameters, Q4_K_M; context 8192 tokens; the same judge for every system and run |
| Sampling, answer model (`qwen3.5:4b`: answers and charts) | temperature 0.7, top_p 0.8, top_k 20, min_p 0, presence_penalty 1.5, repetition_penalty 1.0; **seed 42** (a retry uses seed 42 + its attempt number, so it can differ and stays repeatable) | Qwen's recommended settings for Qwen3.5 without thinking (model card, instruct mode, general tasks). Temperature 0 was tried first and rejected — see below |
| Sampling, judge (`qwen2.5:7b`) | temperature 0, seed 42 | greedy: the same answer always gets the same verdict |

Hardware: RTX 4050 Laptop (6 GB VRAM), 16 GB RAM. No API model is configured; if one is added, its runs are reported separately.

**Runtime.** Phases 2 and 3 ran on Ollama 0.35.0. Ollama updated itself to **0.40.0** on 2026-10-07 and repackaged `qwen3.5:4b` and `embeddinggemma` (same parameters and quantisation; the judge model was untouched). Before the held-out run this was checked on the old sets only (runs `*_ollama040-check`, 2026-10-08): fresh embeddings equal the stored index vectors (cosine 1.0000 on 40 chunks), and every verdict on the 75 old questions equals the Ollama 0.35 check run except EV-07, which the retry fix corrected (eval D 0.91, A 0.73; held-out v1 D 0.90, A 0.82). Phase 4 runs entirely on Ollama 0.40.0.

**Why not temperature 0 for the answer model.** Phase 3 showed 10–20% of verdicts changing between runs of unchanged code at temperature 0.1, so temperature 0 was tried (run `*_phase3-check`, 2026-10-03). Thinking mode is off, but greedy decoding still produced truncated output: 3 of 291 model calls on the eval set ran to the 512-token limit and 2 decompositions failed, against 0 of 904 calls in the four earlier runs at temperature 0.1; a retry at temperature 0 repeats the same output, so it cannot recover. As agreed in advance for that case, the answer model uses Qwen's recommended sampling with a fixed seed instead. No looping text was found in any run.

## Scoring rule for clarification requests (fixed 2026-10-03, before held-out v3 was opened)

GRACE asks which company is meant when a question names none and the data cannot identify one. How that is scored is fixed here, in advance:

- **A question whose reference marks it as ambiguous:** asking for clarification counts as **correct**.
- **Any other question:** asking for clarification counts as **wrong** — the question was answerable.
- **The number of clarification requests is reported separately**, per mode, next to the accuracy figures.

How the rule is applied (`app/evaluation/metrics.py`, the same for every mode and run):

- **Clarification request:** an answer of at most 80 words that asks the user which company is meant ("Which company do you mean?", "please specify the company", "could you clarify which company…" and close variants). A statement is not a request: "the evidence does not identify which company…" in a partial answer is graded by the judge as usual (found on the old sets, EV-11, and corrected before any held-out run). Nor is an answer that goes on to answer the question.
- **Reference marks ambiguity:** the reference answer says the question is ambiguous or that the right answer is to ask (the words "ambiguous", "clarif…", "ask which", "which company is meant").
- **Verdict:** set by this rule, not by the judge model, and labelled `judged_by: clarification rule` in the records.
- **Checked on the old sets only:** exactly one of their 75 references is marked ambiguous (HO-06). Held-out v3 was not opened to write or test the rule.

## Phase 4 protocol (fixed before the run)

1. Verify the SHA-256 of `heldout_v3.jsonl` against the table below; abort on mismatch.
2. Run modes **A and D three times each** on held-out v3 with the fixed configuration above, with answer-model **seeds 42, 43 and 44** (one per run; with a single seed the three runs would repeat nearly the same answers and the range would understate variation). Run the other ablations (B, C, E, F) once, with seed 42, if time allows. RAGAS metrics are not part of this run; they can be computed later from the saved answers.
3. Report, per category **with n**, the **mean and the range** over the three runs; apply the clarification rule above and report clarification requests separately.
4. Hand-check 20 judge verdicts and report the disagreement rate: drawn with seed 2026 from the judge-graded A and D records of the three runs (`scripts/aggregate_runs.py --sample 20 --sample-seed 2026`); rule-graded clarification requests are not judge verdicts and are excluded.
5. Nothing is tuned after the held-out set has been run.

## Phase 4 result (2026-10-08) — the final comparison

Full report: `PHASE4_REPORT.md`. Held-out v3, 50 questions, hash verified before every run; the fixed configuration above, local models only, Ollama 0.40.0, code at commit `71f292c`. Runs: `*_heldout_v3_phase4-seed42`, `-seed43`, `-seed44` (A and D) and `*_heldout_v3_phase4-ablations` (B, C, E, F, seed 42).

Answer correctness, mean over three runs (lowest – highest run):

| Category | n | A (baseline) | D (GRACE) |
|---|---|---|---|
| implicit_company | 10 | 0.32 (0.30–0.35) | 0.55 (0.50–0.60) |
| role_wording | 10 | 0.68 (0.65–0.70) | 0.65 (0.60–0.70) |
| strategy_text | 12 | 0.72 (0.71–0.75) | 0.78 (0.75–0.79) |
| chart | 8 | 0.56 (0.38–0.69) | 0.54 (0.38–0.69) |
| board_comparison | 5 | 0.43 (0.40–0.50) | 0.50 (0.50–0.50) |
| change_over_time | 5 | 0.50 (0.40–0.60) | 0.50 (0.40–0.60) |
| **all** | **50** | **0.56 (0.52–0.59)** | **0.61 (0.60–0.62)** |

- **Significance:** D − A = +0.06, 95% bootstrap interval −0.03 to +0.14 over the 50 questions (D better on 14, worse on 11, equal on 25). The overall difference is not reliable; only the implicit-company category shows a clear gain.
- **Clarification requests (reported separately):** A 0 in every run; D 2 in every run (H3-05, H3-10), 1 of them correct by the rule each time (H3-10).
- **Ablations, one run each (all 50):** B no escalation 0.61 · C no vision 0.62 · E no temporal graph 0.60 · F no schema guidance 0.62, against D 0.62 and A 0.52 with the same seed. No component shows a measurable contribution on this set.
- **Judge hand-check:** 5 of 20 sampled verdicts disagreed with (25%), all one step apart; 4 were lenient verdicts on D answers. Checked by an AI assistant, not a second human reader (`results/phase4_handcheck_sample.md`).
- **Main failures of D:** graph lookups that found nothing and fell back to the baseline (30 of 150 answers took the fallback and scored 0.18); one wrong name from an extraction error in the graph (H3-16); company identification on H3-02, H3-03, H3-05, H3-09; dense pay-versus-performance charts.
- **Regressions against A:** H3-03, H3-17, H3-21, H3-30, H3-37, H3-38.
- **Cost:** 22.8–28.5 s per question for D against 5.0–8.0 s for A.
- **Not run:** an API configuration (none is configured) and RAGAS metrics.
- **Nothing was tuned after these runs.** Held-out v3 has now been seen and counts as development data for any later change.

## Corpus snapshot `v2-phase4-corpus` (2026-10-08)

The state every Phase 4 result was produced on: 10 companies, 42 filings. The code is the git tag `v2-phase4-corpus`. The vector index and the graph are not in git, so they were saved next to the repository in `../snapshots/v2-phase4-corpus/` (outside the repo, local only):

| File | Content | SHA-256 |
|---|---|---|
| `chroma.tar` | `backend/data/chroma` (all collections, including `graphrag_chunks_embgemma`, 18 776 chunks) | `a4b7ac39e5b6f9177a6e89aa9c22b295831df7cfc1f0fb21cb7be51ab246bb80` |
| `neo4j.dump` | `neo4j-admin database dump neo4j` (Neo4j 5 community; 1 286 nodes, 898 relationships) | `5805d5d8f84c8da62ec1c8f241048ec189a96dc5b1dd8aedf29ce988a9384cac` |
| `manifest.json` | the 42-filing manifest | `4d58e8aff9b6679b26c1a9dc048a900c2d54f8478bd885a0f56416886c931fed` |

To reproduce Phase 4 after the corpus grows: check out the tag, unpack `chroma.tar` over `backend/data/chroma`, and load the dump with `neo4j-admin database load neo4j --from-stdin --overwrite-destination` while the database is stopped.

## Phase 5 selection rule for new companies (fixed 2026-10-08, before any download)

- **Rule:** US-listed semiconductor, semiconductor-equipment or EDA companies that file both a 10-K and a DEF 14A, excluding companies already in the corpus. Selection is by line of business, not by SIC code. 20-F filers are excluded.
- **Filings per company:** the latest 10-K, the latest DEF 14A and the previous year's DEF 14A, within the filing-date window of the existing corpus (2024-09-24 to 2026-09-24).
- **Skyworks and Qorvo:** their merger closed on 2026-10-05 and Qorvo is now a Skyworks subsidiary. Only pre-merger filings are ingested, and answers about either company are worded "reported in filings through …".

## Phase 5 (2026-10-08): 36 filings from 12 new companies

Full report: `PHASE5_REPORT.md`; per-company coverage: `results/phase5_coverage.md`.

- **Corpus now:** 22 companies, 78 filings, 35 191 indexed chunks (was 10, 42 and 18 776). Added by the rule above: ADI, MCHP, ON, MRVL, MPWR, TER, ENTG, MKSI, SNPS, CDNS, SWKS, QRVO. Skipped as already present: Intel, Broadcom, Micron, Applied Materials.
- **Every evaluation result in this file was measured on the 42-filing corpus** (snapshot `v2-phase4-corpus`). No evaluation has been run on the enlarged corpus; old questions now retrieve from an index nearly twice the size, so their scores may differ.
- **Extraction model:** the new filings' leadership facts were extracted with the fixed configuration (`qwen3.5:4b`). The original 42 filings' cached extractions are older and were not redone.
- **Skyworks and Qorvo:** graph facts read "reported in filings from … through 2026-04-03" (Skyworks) or "… through 2026-06-26" (Qorvo), and answers about either carry a note with that date (`app/tools/company_status.py`, `data/metadata/company_status.json`).

## How the temporal graph's dates are reported

Leadership edges carry `valid_from` and `valid_to`. Both are **filing dates**: the date of the first filing that reported the fact and of the first filing that no longer did. Answers, evidence text and the UI word them as "reported in filings from … to …" (or "to the latest filing" while still reported) — never as the dates a person started, served or left. Phase 3 found the earlier wording was graded wrong, correctly (EV-27).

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

# GRACE: Schema-Grounded Agentic Retrieval with Confidence-Scored Escalation and a Temporally Versioned Knowledge Graph for Financial Filings

*Draft v0.1 — 2026-09-30. Cells marked ⟦R⟧ are filled from evaluation run `backend/eval/results/20260930T130405Z_evaluation` (and the post-vision re-run). Citations marked [verify] must be checked against the published versions before submission.*

---

## Abstract

Retrieval-augmented generation (RAG) over regulatory filings fails in two characteristic ways: a single retriever is chosen up front and its weak evidence is passed to the generator unexamined, and facts that change over time (who is the CEO, who sits on the board) are stored as timeless triples, so "now" and "then" questions collapse into one answer. We present GRACE, an agentic GraphRAG system that (1) decomposes a question into sub-questions *grounded in the live schema* of its knowledge graph, so every sub-question is routed to a tool that can actually answer it; (2) scores the evidence each tool returns with a categorical self-critique and *escalates* to an alternative tool (text, graph, or chart vision) when the score falls below a threshold; and (3) answers leadership questions from a *temporally versioned* graph in which each filing is a dated snapshot and edges carry validity intervals rather than being overwritten. Every claim in the final answer cites the chunk, graph edge or chart it came from and is checked against that source. On a 50-question multi-hop benchmark over 42 SEC filings (10-K and DEF 14A) from ten semiconductor companies, run entirely on a local 7B model, GRACE improves answer correctness over a vector-only baseline from ⟦R⟧ to ⟦R⟧; ablations attribute ⟦R⟧ points to escalation, ⟦R⟧ to temporal versioning on temporal questions, and ⟦R⟧ to schema grounding.

---

## 1 Introduction

Analysts ask questions about company filings that no single retriever answers well. "Which third-party foundries does AMD rely on?" is a text question; "Do NVIDIA and Intel share any directors?" is a join over two proxy statements; "Who was Intel's CEO in the earlier filing, and who is it now?" needs facts *with their validity period*; "What does NVIDIA's stock-performance graph show?" needs a chart. Standard RAG embeds the question once, retrieves the top-k chunks and hopes the generator copes. Agentic RAG systems let the model choose a tool, but the choice is made before any evidence is seen, and a wrong or weak choice is rarely revisited.

GRACE is built around three decisions:

1. **Plan against what the graph actually contains.** The decomposer receives the live Neo4j schema (labels, relationship types, properties), and its routing is then *checked* against that schema in code: a sub-question routed to the graph for a relationship the schema does not have is rerouted to text search, and a "who is the CEO / who is on the board" text lookup is routed to the graph when the schema holds that relationship. Changing the schema changes the plan.
2. **Measure evidence before trusting it.** After every tool call, a scorer rates whether the evidence answers the sub-question on a six-band rubric. Below 0.70 the system escalates to the next tool (or the tool the scorer suggests), up to two escalations per sub-question, and keeps the best-scoring evidence. Every escalation is logged.
3. **Never overwrite a fact that changed.** Each filing yields a dated leadership snapshot; replaying snapshots in date order opens and closes edges (`valid_from`, `valid_to`). "Current" means `valid_to IS NULL`; history is ordered by `valid_from`. Both are filing dates: a fact is "reported in filings from `valid_from` to `valid_to`", and answers state it in those words rather than as dates of service.

**Contributions.**
- A schema-grounded decomposition procedure that binds sub-question routing to the live graph schema, with deterministic guards against the model copying entities from its prompt.
- A confidence-scored escalation cascade across heterogeneous retrievers (dense text, Cypher over a property graph, a vision-language model over chart images), with a categorical rubric that avoids score anchoring in small local models.
- A temporally versioned incremental graph built from dated regulatory snapshots, with grounding and entity-resolution rules that make the version history correct on real filings (e.g. Intel's 2024–25 CEO transition via interim co-CEOs).
- An evaluation on a 50-question, 8-category benchmark with six ablation modes, run fully locally (Qwen2.5-7B, 6 GB VRAM).

---

## 2 Related work

**Graph-based RAG.** GraphRAG (Edge et al., 2024) [verify] builds an entity graph and community summaries for query-focused summarisation; HippoRAG (Gutiérrez et al., 2024) [verify] uses personalised PageRank over an extracted graph for multi-hop recall. Both treat the graph as static and choose the retrieval strategy globally rather than per sub-question.

**Adaptive and self-correcting retrieval.** Self-RAG (Asai et al., 2023) [verify] trains a model to emit reflection tokens that decide when to retrieve and whether a passage is relevant; CRAG (Yan et al., 2024) [verify] grades retrieved documents and falls back to web search when they are poor; Adaptive-RAG (Jeong et al., 2024) [verify] classifies query complexity to pick a retrieval strategy. GRACE differs in three ways: the critique is applied per *sub-question*, the fallback is to a structurally different retriever (graph, vision) rather than more text, and it requires no fine-tuning — the rubric is prompted and mapped to scores.

**Question decomposition.** Self-Ask (Press et al., 2023) [verify] and IRCoT (Trivedi et al., 2023) [verify] interleave decomposition and retrieval over text. Text-to-Cypher systems generate graph queries from a schema, but do not use the schema to decide *whether* the graph should be queried at all.

**Temporal knowledge graphs for LLM systems.** Zep/Graphiti (Rasmussen et al., 2025) [verify] maintains bi-temporal edges for agent memory built from conversations. GRACE applies interval versioning to *regulatory* snapshots, where the event time is the filing date and the difficulty is extraction noise (e.g. signatories, other companies' titles) rather than conversational updates.

**Financial QA and evaluation.** FinanceBench (Islam et al., 2023) [verify] shows that RAG over filings fails frequently even with strong models. RAGAS (Es et al., 2024) [verify] defines reference-free faithfulness, answer relevancy and context precision, which we reimplement (Section 5.3).

---

## 3 System

*Figure 1: architecture — ingestion (EDGAR → section-aware parent/child chunks → Chroma; leadership extraction → grounding → entity resolution → temporal replay → Neo4j; chart extraction → sidecar metadata) and the LangGraph agent (schema → decomposition → per-sub-question tool → confidence → escalate/accept → synthesis → claim validation). Source: README mermaid diagram.*

### 3.1 Corpus and indexes
- 42 filings (10-K and DEF 14A, 2024–2026) from AMAT, AMD, AVGO, INTC, KLAC, LRCX, MU, NVDA, QCOM, TXN, downloaded from EDGAR as HTML. A corpus check verifies every filing belongs to its company (it caught one company's filings stored under another's CIK).
- **Text:** section-aware hierarchical chunking (parents ≈ 1000 tokens, children ≈ 200 tokens with overlap); children are embedded with `nomic-embed-text` in ChromaDB (≈ 20k vectors). At query time each hit is widened to sentence boundaries from its parent chunk. Company filters come from the corpus manifest; comparisons query each named company separately.
- **Graph:** Neo4j with canonical `Company` nodes per ticker and `Person` nodes; leadership edges `HAS_CEO`, `HAS_EXECUTIVE`, `BOARD_MEMBER` with `valid_from`, `valid_to`, `source_document_id`, `confirmed_by`, `closed_by`, `interim`, `title`. 10 companies, 182 people, 196 versioned edges.
- **Charts:** the images each HTML filing references are downloaded from the EDGAR accession folder and kept when the surrounding text marks them as charts (stock-performance graphs, pay-versus-performance charts); 129 chart assets from 38 filings, each with a sidecar (company, filing, type, caption, page).

### 3.2 Schema-grounded decomposition (Contribution 1)
The decomposer (Qwen2.5-7B, structured JSON) receives the question and the live schema text and returns sub-questions with a tool, dependencies and an entity list. `ground_in_schema` then enforces:
- graph sub-questions whose topic maps to a relationship absent from the schema → vector;
- vector sub-questions that are "who" lookups of a leadership role present in the schema (and not narrative) → graph;
- vision sub-questions → vector when no chart assets exist or vision is disabled.

Two leak guards address a failure specific to small models: they copy entities from few-shot examples. Sub-questions that mention a company the user did not name, or contain an unfilled `<placeholder>`, are dropped (the original question is used if nothing survives); generated Cypher that references an unasked company is refused. Leadership questions about a known company are answered from Cypher templates (current holders, history, board overlap), removing the most error-prone generations.

### 3.3 Confidence-scored escalation (Contribution 2)
For sub-question *q* and tool result *e*, the scorer returns a rating *r* ∈ {irrelevant, mentions_topic, general, partial, substantial, complete}, mapped to {0.10, 0.28, 0.45, 0.62, 0.78, 0.92}, plus `answers_question`, `has_required_entities`, `missing`, and an optional `suggested_tool`. Asking a 7B model for a number made it return the prompt's example value for almost every input; the categorical rubric removed this anchoring. If score < τ = 0.70 and escalations remain (k ≤ 2), the next tool is the scorer's suggestion if untried, otherwise the next untried tool in the order vector → graph → vision (vision is skipped when no charts exist). The best-scoring result is kept, and non-empty evidence from all attempts is merged for synthesis. Each escalation is logged as (sub-question, from-tool, to-tool, old score, new score, reason).

*Algorithm 1: escalation loop (pseudo-code from `orchestrator.py`).*

### 3.4 Temporally versioned graph (Contribution 3)
Each filing produces a leadership snapshot `S_d` at filing date *d*: the CEO(s), executive officers and directors, extracted per section by the LLM and then **grounded** deterministically: a person must appear in the filing text; signatories ("By Order of the Board") are blanked; a CEO title naming another organisation (a director who is CEO elsewhere) is dropped; interim co-CEOs are kept only when the text says so. Names are resolved across filings (case normalisation, nickname forms, middle initials). Snapshots are replayed in date order: a relationship present in `S_d` and open in the graph is *confirmed*; present and absent from the graph is *opened* with `valid_from = d`; open in the graph and absent from `S_d` is *closed* with `valid_to = d` — except that a sitting CEO's board seat is not closed by a proxy that omits it. Nothing is deleted. The result for Intel: Gelsinger → Zinsner and Holthaus (interim co-CEOs) → Tan, each with its interval.

When temporal mode is disabled (ablation E), validity properties are hidden from the schema and templates, and the graph is queried as if timeless.

### 3.5 Vision
For a chart sub-question the tool selects a chart deterministically — only the named company's charts (never another company's), preferring the requested type (stock-performance vs pay-versus-performance), caption overlap, a year named in the question, and the latest filing — and asks Qwen2.5-VL-3B (local, via Ollama) to read the values, given the filing caption as context. Provenance is the chart's asset id, filing and page.

### 3.6 Synthesis and provenance
Synthesis runs once per sub-question (a small context window truncates multi-sub-question prompts from the front), producing claims `{claim, evidence_ids}`, then a short summary. A validator marks a claim *unverified* if its numbers or key clauses do not occur in the cited evidence; an insufficient-evidence fallback reports gaps rather than inventing an answer.

---

## 4 Benchmark

50 questions over the 42 filings in 8 categories: direct factual, multi-hop graph, cross-company, financial metric, temporal, chart interpretation, mixed text+graph, mixed text+visual. Each item has a reference answer, key terms (with accepted alternatives), the tools an ideal path uses, and source documents. References were verified against filing text by scripted phrase checks or against the leadership graph. ⟦Status: author review of the draft set pending.⟧

*Table 1: category counts and example questions.* ⟦R⟧

---

## 5 Experimental setup

### 5.1 Systems (ablation modes)
| Mode | System | Removes |
|---|---|---|
| A | Vector-only RAG (top-8 chunks → answer) | everything agentic |
| B | GRACE without escalation (k = 0) | Contribution 2 |
| C | GRACE without vision | vision tool |
| D | Full GRACE | — |
| E | GRACE, graph treated as timeless | Contribution 3 |
| F | GRACE, decomposition without the schema | Contribution 1 |

All modes use Qwen2.5-7B-Instruct (Q4, `num_ctx` 4096) and `nomic-embed-text` via Ollama on a single 6 GB GPU / 16 GB RAM laptop.

### 5.2 Metrics
- **Answer correctness:** an LLM judge compares the answer with the reference and returns correct / partial / incorrect (1 / 0.5 / 0).
- **Key-term recall:** fraction of reference key terms present (alternatives accepted; negation-aware for "no overlap" answers).
- **RAGAS:** faithfulness, answer relevancy, context precision.
- **Tool-selection accuracy:** fraction of sub-questions whose first-choice tool is in the item's ideal path.
- **Escalation-catch rate:** among sub-questions whose first tool scored below τ, the fraction whose final score reached τ.
- **Latency:** wall-clock per question.

### 5.3 Implementation notes
The `ragas` package could not be imported alongside the installed LangChain version, so the three RAGAS metrics were reimplemented from their published definitions with the local model as judge; absolute values are therefore not comparable with RAGAS numbers reported using GPT-4-class judges, but they are comparable across our modes.

---

## 6 Results

*Table 2: main results by mode (mean over 50 questions).*
| Mode | Correctness | Key-term recall | Faithfulness | Answer rel. | Context prec. | Tool acc. | Esc.-catch | Latency (s) |
|---|---|---|---|---|---|---|---|---|
| A | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | — | — | ⟦R⟧ |
| B | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | — | ⟦R⟧ |
| C | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ |
| D | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ |
| E | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ |
| F | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ | ⟦R⟧ |

*Table 3: correctness by category × mode.* ⟦R⟧

**6.1 Does escalation help? (B vs D)** ⟦R: overall delta; per category; escalation-catch rate; which transitions (vector→graph, graph→vector, …) recover most; cost in latency.⟧

**6.2 Does temporal versioning help? (E vs D, temporal category)** ⟦R⟧

**6.3 Does schema grounding help? (F vs D; tool-selection accuracy)** ⟦R⟧

**6.4 Vision (C vs D, chart and mixed-visual categories)** ⟦R: from the post-vision re-run; note that the main run predates chart extraction, so C ≡ D there.⟧

**6.5 Error analysis.** ⟦R: 10–15 failures sampled from D, classified as retrieval miss / wrong tool / extraction error / synthesis error / judge error.⟧

---

## 7 Discussion and limitations
- **Small local model.** All components run on a 7B model; several design choices (categorical ratings, Cypher templates, leak guards, per-sub-question synthesis) exist because of its failure modes. We expect the cascade's gains to change, possibly shrink, with stronger models, and report this as a limitation rather than a claim.
- **Judge bias.** The correctness and RAGAS judges use the same model family as the system. Key-term recall is reported as a judge-free check.
- **Benchmark size and authorship.** 50 questions written by the system's author; ⟦inter-annotator check if done⟧.
- **Graph scope.** Versioning covers leadership relationships only; business relationships (suppliers, competitors) are sparse.
- **Charts.** Chart images exist only where filings embed them; tables rendered as HTML are handled as text.
- **Temporal resolution.** Validity is bounded by filing dates, not the true event dates stated in the text. Answers therefore say a fact was "reported in filings from … to …"; an early version presented the same dates as dates of service, which is wrong (an interim co-CEO "from 2025-01-31 to 2025-03-27" had in fact served from December 2024).

## 8 Conclusion
⟦2–3 sentences after results.⟧

---

## References [verify all]
- Asai, A., Wu, Z., Wang, Y., Sil, A., Hajishirzi, H. (2023). Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection. arXiv:2310.11511.
- Edge, D., et al. (2024). From Local to Global: A Graph RAG Approach to Query-Focused Summarization. arXiv:2404.16130.
- Es, S., James, J., Espinosa-Anke, L., Schockaert, S. (2024). RAGAS: Automated Evaluation of Retrieval Augmented Generation. EACL (demo). arXiv:2309.15217.
- Gutiérrez, B. J., et al. (2024). HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models. arXiv:2405.14831.
- Islam, P., et al. (2023). FinanceBench: A New Benchmark for Financial Question Answering. arXiv:2311.11944.
- Jeong, S., et al. (2024). Adaptive-RAG: Learning to Adapt Retrieval-Augmented Large Language Models through Question Complexity. NAACL.
- Press, O., et al. (2023). Measuring and Narrowing the Compositionality Gap in Language Models (Self-Ask). Findings of EMNLP.
- Rasmussen, P., et al. (2025). Zep: A Temporal Knowledge Graph Architecture for Agent Memory. arXiv:2501.13956.
- Trivedi, H., et al. (2023). Interleaving Retrieval with Chain-of-Thought Reasoning for Knowledge-Intensive Multi-Step Questions (IRCoT). ACL.
- Yan, S.-Q., et al. (2024). Corrective Retrieval Augmented Generation. arXiv:2401.15884.

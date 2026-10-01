# Patent Claim Outline — GRACE

*Working outline for discussion with a registered patent agent. Not legal advice, and not a filing-ready claim set. Draft 2026-09-30.*

## Before anything is published
- **File first, publish second.** A paper, a public GitHub repository, a public demo or a thesis deposited in a library can count as prior disclosure of the invention. Grace periods for one's own disclosures are narrow and jurisdiction-specific (India's Patents Act allows only limited exceptions). Ask the agent whether to file a **provisional application** before the paper is submitted, the repository is made public, or the viva is held in public.
- **Software subject matter.** India's Patents Act s. 3(k) excludes "computer programme per se"; the EPO and the USPTO have analogous tests. The claims below are framed around technical effects: fewer erroneous retrievals reaching the generator, bounded memory for local inference, and data integrity of versioned records. The agent should shape the final wording.
- **Inventorship.** Record who conceived each claimed element (student(s), guide). Prepare dated evidence of conception: this repository's history and the build logs.

---

## Title (working)
System and method for confidence-scored escalation across heterogeneous retrievers with a temporally versioned knowledge graph built from dated regulatory snapshots.

## Field
Information retrieval and question answering over document collections using language models; specifically, multi-retriever routing with automatic self-assessment, and knowledge graphs whose facts carry validity intervals derived from dated source documents.

## Problem addressed
1. A retrieval-augmented system commits to one retriever before seeing any evidence, and passes weak evidence to the generator unexamined. This produces unsupported answers.
2. Knowledge graphs built from periodic filings overwrite or duplicate facts that change (officers, directors). The system cannot tell the current holder of a role from a former one, and cannot show when the change occurred.
3. Small, locally hosted language models used for planning copy entities from their prompt examples into unrelated queries. A plan can then target a different company from the one asked about.

---

## Independent claim A: escalation cascade (primary)
A computer-implemented method comprising:
1. receiving a natural-language question;
2. obtaining, at query time, a schema of a knowledge graph (node labels, relationship types, properties);
3. decomposing the question with a language model into sub-questions, each assigned one of a plurality of heterogeneous retrieval tools (at least: dense text retrieval, structured graph query, and image analysis of document figures), with dependencies between sub-questions;
4. **validating each assignment against the schema**: reassigning a sub-question assigned to the graph tool when the relationship it requires is absent from the schema, and assigning a role-lookup sub-question to the graph tool when the schema contains the corresponding relationship;
5. for each sub-question in dependency order: executing the assigned tool; obtaining from a language model a **categorical evidence-sufficiency rating** selected from an ordered set of bands; mapping the band to a numeric score; and, when the score is below a threshold and an escalation budget remains, selecting a different tool (the tool named by the rating step if not yet tried, otherwise the next untried tool in a predetermined order, skipping tools whose inputs do not exist), executing it, and rating its evidence again;
6. retaining, for each sub-question, the highest-scoring evidence and merging non-empty evidence from all attempts;
7. generating an answer composed of claims, each linked to identifiers of the evidence items supporting it; and
8. recording, for each escalation, the sub-question, source tool, target tool, scores before and after, and the reason.

**Dependent claims (A):**
- A2. The ordered bands are {irrelevant, mentions topic, general, partial, substantial, complete}, and the rating step also returns whether required named entities are present and a list of missing facts.
- A3. Before execution, a sub-question is discarded if it names an entity (e.g. company) not named in the question, or contains an unfilled template placeholder; if no sub-question remains, the original question is used as the only sub-question.
- A4. A generated graph query is refused (low score, forcing escalation) if it references an entity not named in the question.
- A5. For recognised role questions about a named entity, the graph query is instantiated from a fixed template instead of being generated.
- A6. The image tool selects a figure only from documents of the entity named in the question, by figure type inferred from the question, caption overlap, a named year, and document recency. It supplies the selected image with its source caption to a vision-language model.
- A7. After answer generation, each claim is marked unverified when numerals or key clauses in the claim do not occur in its linked evidence.
- A8. The text tool restricts retrieval to documents of each named entity via a corpus manifest, and issues one retrieval per entity when several are named.
- A9. The escalation order, threshold and budget are configuration parameters. Disabling individual steps yields a set of ablated systems for measurement.

## Independent claim B: temporally versioned graph from dated snapshots
A computer-implemented method comprising:
1. for each document in a collection of dated regulatory filings about one or more organisations, extracting with a language model a **snapshot** of role relationships (chief executive, executive officers, directors) at the filing date;
2. **grounding** each extracted relationship deterministically against the document text. This includes discarding a person not present in the text, discarding signatory mentions, discarding a chief-executive title that names a different organisation, and accepting interim or co-holder status only when the text states it;
3. resolving person identities across documents (case normalisation, nickname forms, initials);
4. replaying the snapshots in filing-date order against a graph store:
   - opening an edge with a start date equal to the filing date for a relationship new in the snapshot;
   - marking an open edge as confirmed by the document when the snapshot repeats it;
   - closing an open edge with an end date equal to the filing date when the snapshot omits it, subject to exception rules (e.g. a sitting chief executive's board seat is not closed by a filing that omits it);
   - never deleting an edge;
5. answering "current" queries from edges without an end date, and historical queries from edges ordered by start date, with each answer citing the documents that opened, confirmed or closed the edge.

**Dependent claims (B):**
- B2. Each edge stores the opening document, the confirming documents, the closing document, an interim flag, and a title.
- B3. The replay is idempotent and can be re-run from cached extractions without invoking the language model.
- B4. Organisations are represented by one canonical node per identifier (e.g. ticker), and extracted organisation names are resolved to it from a manifest of aliases.

## Independent claim C: system
A system comprising one or more processors and memory storing instructions that perform the method of claim A using the graph of claim B. It also comprises an interface that streams, per sub-question, the assigned tool, the rating, each escalation, and the claims with their evidence.

## Independent claim D: medium
A non-transitory computer-readable medium storing instructions that cause a processor to perform the method of claim A (and/or B).

---

## Figures to prepare
1. System architecture (ingestion → indexes → agent → interface).
2. Flowchart of claim A: decomposition → schema validation → tool → rating → escalate/accept loop → synthesis → validation.
3. Rating-band-to-score table and escalation decision logic.
4. Flowchart of claim B: snapshot extraction → grounding → identity resolution → date-ordered replay (open / confirm / close).
5. Worked example: Intel CEO edges over three filings (Gelsinger → interim co-CEOs → Tan) with their intervals.
6. Example interface trace showing an escalation fork and cited claims.

## Distinctions from prior art to discuss with the agent
| Prior art (to be searched formally) | What it does | Difference claimed |
|---|---|---|
| Self-RAG (Asai et al. 2023) | Fine-tuned reflection tokens decide retrieval and relevance | No fine-tuning; categorical rating per sub-question; escalates to structurally different retrievers (graph, vision), not only re-retrieval |
| CRAG (Yan et al. 2024) | Grades documents; falls back to web search | Fallback among local heterogeneous tools chosen by rating and suggestion; schema-validated plan before retrieval |
| Adaptive-RAG (Jeong et al. 2024) | Classifies query complexity up front | Decision is made after seeing evidence, per sub-question |
| GraphRAG (Edge et al. 2024), text-to-Cypher systems | Graph from text; queries generated from schema | Schema used to *validate routing*; leak guards; templates |
| Zep / Graphiti (Rasmussen et al. 2025) | Bi-temporal edges for conversational agent memory | Validity from dated regulatory snapshots; grounding rules for filing extraction noise; confirm/close provenance |

## Evidence of effect (to attach once measured)
- Ablation B vs D: correctness and escalation-catch rate ⟦R⟧.
- Ablation E vs D on temporal questions ⟦R⟧.
- Ablation F vs D, tool-selection accuracy ⟦R⟧.
- Leak-guard incidents prevented (count of `decomposition_leak_dropped` / `cypher_company_leak` events in logs) ⟦R⟧.

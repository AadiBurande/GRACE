"""
Vector search: company filters from the manifest, per-company retrieval for
comparisons, and parent expansion to whole sentences.

Previously the tool guessed document IDs from a hard-coded ticker map, kept
only the first company a question named, and its parent expansion looked for
parents in Chroma (where only children are indexed), so it never ran.
"""

import app.tools.vector_search_tool as vs


class TestManifestDocuments:
    def test_all_filings_of_a_company(self):
        docs = vs.company_documents(["INTC"])
        assert docs and all(d.startswith("DOC-INTC-") for d in docs)
        assert any("DEF14A" in d for d in docs) and any("10-K" in d for d in docs)

    def test_filing_type_filter(self):
        docs = vs.company_documents(["NVDA", "AMD"], "10-K")
        assert docs and all("-10-K-" in d for d in docs)
        assert {d.split("-")[1] for d in docs} == {"NVDA", "AMD"}

    def test_only_real_documents(self):
        # KLA has a 2024 proxy; nobody has a 2023 filing — no guessed IDs
        assert not [d for d in vs.company_documents(["KLAC"]) if d.endswith("2023")]


PARENT = (
    "Our products are used in data centers. We rely on TSMC to manufacture our GPUs, "
    "and a disruption there would harm us. We also use Samsung for memory. Demand is cyclical."
)


class TestSentenceExpansion:
    def test_mid_sentence_child_is_widened_to_sentence_boundaries(self):
        child = "TSMC to manufacture our GPUs, and a disruption there would ha"
        out = vs.expand_to_sentences(child, PARENT)
        assert out == "We rely on TSMC to manufacture our GPUs, and a disruption there would harm us."

    def test_child_at_parent_start(self):
        out = vs.expand_to_sentences("Our products are used in data", PARENT)
        assert out == "Our products are used in data centers."

    def test_child_already_ending_a_sentence_is_not_extended(self):
        out = vs.expand_to_sentences("We also use Samsung for memory.", PARENT)
        assert out == "We also use Samsung for memory."

    def test_widening_is_bounded(self):
        parent = "x" * 1000 + " child text here " + "y" * 1000
        out = vs.expand_to_sentences("child text here", parent, max_extra=50)
        assert out == "child text here"

    def test_child_not_in_parent_is_unchanged(self):
        assert vs.expand_to_sentences("unrelated", PARENT) == "unrelated"


class _Collection:
    """Fake Chroma collection: returns one hit per document in the $in / $eq filter."""

    def __init__(self):
        self.wheres = []

    def query(self, query_embeddings, n_results, include, where=None):
        self.wheres.append(where)
        conds = where.get("$and", [where]) if where else []
        docs = []
        for c in conds:
            f = c.get("document_id")
            if f:
                docs = f.get("$in") or [f["$eq"]]
        docs = docs[:n_results]
        return {
            "documents": [[f"text from {d}." for d in docs]],
            "metadatas": [[{"document_id": d, "section": "Item 1A", "page_start": 1, "page_end": 2,
                            "parent_chunk_id": ""} for d in docs]],
            "distances": [[0.2 + i * 0.01 for i in range(len(docs))]],
            "ids": [[f"CH-{d}" for d in docs]],
        }


class _LLM:
    async def embed(self, texts):
        return [[0.1, 0.2]]


class TestRetrieval:
    async def test_comparison_queries_each_company(self, monkeypatch):
        coll = _Collection()
        monkeypatch.setattr(vs, "get_llm_provider", lambda: _LLM())
        monkeypatch.setattr(vs, "get_embedder", lambda: _LLM())
        monkeypatch.setattr(vs.chroma_client, "get_or_create_collection", lambda *a, **k: coll)
        monkeypatch.setattr(vs.settings, "retrieval_section_boost", False)

        r = await vs.run_vector_search("Compare the supplier risks of NVIDIA and AMD")

        assert len(coll.wheres) == 2
        docs = {ref.document_id for ref in r.source_refs}
        assert any(d.startswith("DOC-NVDA-") for d in docs)
        assert any(d.startswith("DOC-AMD-") for d in docs)
        assert all("-10-K-" in d for d in docs)   # supplier question → annual reports

    async def test_company_from_prior_findings_when_question_names_none(self, monkeypatch):
        coll = _Collection()
        monkeypatch.setattr(vs, "get_llm_provider", lambda: _LLM())
        monkeypatch.setattr(vs, "get_embedder", lambda: _LLM())
        monkeypatch.setattr(vs.chroma_client, "get_or_create_collection", lambda *a, **k: coll)

        r = await vs.run_vector_search("Which foundries does it use?", context="[Prior finding]: Intel's CEO is Lip-Bu Tan")
        assert r.source_refs and all(ref.document_id.startswith("DOC-INTC-") for ref in r.source_refs)


class TestYears:
    def test_fiscal_year_picks_the_10k_whose_year_ends_then(self):
        # Intel's fiscal 2025 ends Dec 2025 and is reported in the 10-K filed January 2026
        assert vs.company_documents(["INTC"], "10-K", "What was Intel's net revenue in 2025?") == ["DOC-INTC-10-K-2026"]
        # NVIDIA's fiscal 2026 ends January 2026
        assert vs.company_documents(["NVDA"], "10-K", "NVIDIA's revenue in fiscal 2026") == ["DOC-NVDA-10-K-2026"]
        # Lam's fiscal 2025 ends June 2025, filed August 2025
        assert vs.company_documents(["LRCX"], "10-K", "Lam revenue in fiscal 2025") == ["DOC-LRCX-10-K-2025"]

    def test_two_years_keep_both_filings(self):
        docs = vs.company_documents(["AMD"], "10-K", "How did AMD's revenue change from 2024 to 2025?")
        assert sorted(docs) == ["DOC-AMD-10-K-2025", "DOC-AMD-10-K-2026"]

    def test_named_filing_year(self):
        assert vs.company_documents(["AMD"], None, "Which director joined AMD according to its 2026 proxy statement?") \
            == ["DOC-AMD-DEF14A-2026"]

    def test_year_outside_the_corpus_keeps_everything(self):
        assert len(vs.company_documents(["INTC"], "10-K", "Intel's revenue in 2019")) == 2

    def test_per_company(self):
        docs = vs.company_documents(["INTC", "NVDA"], "10-K", "Intel and NVIDIA revenue in 2025")
        # Intel FY2025 → filed 2026; NVIDIA FY2025 ends Jan 2025 → filed 2025
        assert sorted(docs) == ["DOC-INTC-10-K-2026", "DOC-NVDA-10-K-2025"]

    def test_revenue_questions_target_10ks(self):
        assert any(c in "what was intel's revenue" for c in vs._TEN_K_CUES)

"""
Unit tests for provenance resolution and synthesis guards added in Phase 7.

- provenance.tracker.build_source_records: evidence registry → source records
- agents.events.confidence_state: score → verified / escalate / flagged
- agents.synthesis: evidence items tagged with their sub-question, merged
  results map chunks to text refs only, template-echo claims are detected
"""

from __future__ import annotations

import pytest

from app.agents.events import confidence_state
from app.agents.synthesis import _is_template_echo, build_evidence_registry
from app.models.retrieval import SourceReference, ToolName, ToolResult
from app.provenance.tracker import build_source_records


# ── build_source_records ─────────────────────────────────────────────────────

class TestBuildSourceRecords:
    def test_text_chunk_record(self):
        records = build_source_records([{
            "evidence_id": "E1", "tool": "vector", "document_id": "DOC-A", "page_start": 3,
            "page_end": 5, "section": "Item 1A Risk Factors", "chunk_id": "CH-9",
            "text": "Risk text.", "similarity": 0.7, "sub_question_id": "SQ-2", "filing_type": "10-K",
        }])
        r = records[0]
        assert r["source_id"] == "E1"
        assert r["source_type"] == "text_chunk"
        assert (r["page"], r["page_end"]) == (3, 5)
        assert r["chunk_id"] == "CH-9"
        assert r["sub_question_id"] == "SQ-2"

    def test_graph_record_parses_rows_nodes_and_relationship(self):
        records = build_source_records([{
            "evidence_id": "E2", "tool": "graph", "document_id": "Knowledge Graph",
            "text": "Found 2 result(s):\n  1. supplier: TSMC, client: NVIDIA Corporation, Inc.\n  2. supplier: SK Hynix, client: NVIDIA",
            "cypher": "MATCH (s:Company)-[r:SUPPLIES|CUSTOMER_OF]->(c:Company) RETURN s.name AS supplier",
        }])
        r = records[0]
        assert r["source_type"] == "graph_relationship"
        assert r["relationship"] == "SUPPLIES"
        # Values containing commas stay intact
        assert r["rows"][0] == {"supplier": "TSMC", "client": "NVIDIA Corporation, Inc."}
        assert r["node_ids"] == ["TSMC", "NVIDIA Corporation, Inc."]
        assert len(r["rows"]) == 2

    def test_graph_record_without_cypher_or_rows(self):
        r = build_source_records([{"evidence_id": "E3", "tool": "graph", "text": "No results found."}])[0]
        assert r["relationship"] is None
        assert r["node_ids"] == [] and r["rows"] == []

    def test_chart_record_without_image_on_disk(self, tmp_path, monkeypatch):
        from app.provenance import tracker
        monkeypatch.setattr(tracker.settings, "images_dir", str(tmp_path))
        r = build_source_records([{"evidence_id": "E4", "tool": "vision", "asset_id": "IMG-1", "document_id": "DOC-A"}])[0]
        assert r["source_type"] == "chart"
        assert r["asset_id"] == "IMG-1"
        assert r["image_url"] is None

    def test_chart_record_with_image_on_disk(self, tmp_path, monkeypatch):
        from app.provenance import tracker
        monkeypatch.setattr(tracker.settings, "images_dir", str(tmp_path))
        (tmp_path / "DOC-A").mkdir()
        (tmp_path / "DOC-A" / "IMG-1_p4.png").write_bytes(b"png")
        r = build_source_records([{"evidence_id": "E4", "tool": "vision", "asset_id": "IMG-1", "document_id": "DOC-A"}])[0]
        assert r["image_url"] == "/images/DOC-A/IMG-1_p4.png"


# ── confidence_state ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("score,state", [
    (0.95, "verified"), (0.70, "verified"), (0.69, "escalate"),
    (0.40, "escalate"), (0.39, "flagged"), (0.0, "flagged"),
])
def test_confidence_state_thresholds(score, state):
    assert confidence_state(score) == state


# ── Synthesis: evidence registry + guards ────────────────────────────────────

def _vector(n: int, doc: str = "DOC-V") -> ToolResult:
    chunks = [f"  [{i+1}] (similarity=0.70) {doc} | Item 1 Business | pages 1-2\n      chunk {i+1} text"
              for i in range(n)]
    return ToolResult(
        content=f"Found {n} relevant chunk(s):\n\n" + "\n\n".join(chunks),
        source_refs=[SourceReference(source_type="text_chunk", document_id=doc, chunk_id=f"CH-{i}") for i in range(n)],
        raw_confidence=0.7, tool_name=ToolName.VECTOR_SEARCH,
    )


class TestEvidenceRegistry:
    def test_items_are_tagged_with_their_sub_question(self):
        items = build_evidence_registry([_vector(2), _vector(1)], ["SQ-a", "SQ-b"])
        assert [i.sub_question_id for i in items] == ["SQ-a", "SQ-a", "SQ-b"]
        assert [i.evidence_id for i in items] == ["E1", "E2", "E3"]

    def test_merged_result_maps_chunks_to_text_refs_not_graph_refs(self):
        graph_ref = SourceReference(source_type="graph_relationship", node_ids=["TSMC"])
        vec = _vector(2)
        merged = ToolResult(
            content=(
                "--- Evidence from graph (confidence=0.95) ---\nFound 1 result(s):\n  1. supplier: TSMC\n\n"
                f"--- Evidence from vector (confidence=0.70) ---\n{vec.content}"
            ),
            source_refs=[graph_ref, *vec.source_refs],  # graph ref first, as the merge sorts by confidence
            raw_confidence=0.95, tool_name=ToolName.GRAPH_QUERY,
            metadata={"merged_tools": ["graph", "vector"],
                      "tool_metadata": [{"cypher": "MATCH (s)-[:SUPPLIES]->(c) RETURN s.name AS supplier"}, {}]},
        )
        items = build_evidence_registry([merged], ["SQ-1"])
        graph_items = [i for i in items if i.tool == "graph"]
        vector_items = [i for i in items if i.tool == "vector"]
        assert graph_items[0].cypher.startswith("MATCH")
        assert [i.chunk_id for i in vector_items] == ["CH-0", "CH-1"]


@pytest.mark.parametrize("text,echo", [
    ("<specific fact from the evidence that answers the question>", True),
    ("<Company> names <specific rivals> as competitors", True),
    ("NVIDIA names AMD and Intel as competitors.", False),
    ("Revenue grew <10% in Q3 while margins were >60%.", False),
])
def test_template_echo_detection(text, echo):
    assert _is_template_echo(text) is echo

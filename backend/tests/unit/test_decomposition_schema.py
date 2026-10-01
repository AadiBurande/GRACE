"""
Schema-guided decomposition (Research Contribution #1).

Acceptance test from the spec: change the schema, and the decomposition
output changes. The LLM is scripted to route a board question to the graph;
whether that survives depends only on the live schema passed in.
"""

import json

from app.agents import decomposition
from app.agents.decomposition import decompose_question, ground_in_schema, schema_relationship_types
from app.models.retrieval import SubQuestion, ToolName


def _schema(*rel_types: str) -> str:
    rels = ", ".join(rel_types) if rel_types else "(none)"
    return f"=== LIVE KNOWLEDGE GRAPH SCHEMA ===\n\nNode Labels: Company, Person\nRelationship Types: {rels}\n=== END SCHEMA ==="


class ScriptedLLM:
    """Always proposes the same plan: a board lookup (graph) + a risk question (vector)."""

    async def generate(self, prompt, **kwargs):
        self.prompt = prompt
        return json.dumps({"sub_questions": [
            {"question": "Who serves on Intel's board of directors?", "preferred_tool": "graph", "dependencies": []},
            {"question": "What supply chain risks does Intel disclose?", "preferred_tool": "vector", "dependencies": []},
        ]})


async def test_changing_the_schema_changes_the_decomposition(monkeypatch):
    llm = ScriptedLLM()
    monkeypatch.setattr(decomposition, "get_llm_provider", lambda: llm)
    question = "Who is on Intel's board and what supply chain risks does it disclose?"

    with_board = await decompose_question(question, _schema("HAS_CEO", "BOARD_MEMBER"))
    without_board = await decompose_question(question, _schema("HAS_CEO", "SUPPLIES"))

    assert [sq.preferred_tool for sq in with_board] == [ToolName.GRAPH_QUERY, ToolName.VECTOR_SEARCH]
    assert [sq.preferred_tool for sq in without_board] == [ToolName.VECTOR_SEARCH, ToolName.VECTOR_SEARCH]
    # The live schema is in the prompt the model sees
    assert "BOARD_MEMBER" not in llm.prompt and "SUPPLIES" in llm.prompt


class TestGrounding:
    def _graph(self, q: str) -> SubQuestion:
        return SubQuestion(question=q, preferred_tool=ToolName.GRAPH_QUERY)

    def test_topic_with_a_matching_relationship_stays_on_the_graph(self):
        sqs = ground_in_schema([self._graph("Who is the CEO of AMD?")], _schema("HAS_CEO"))
        assert sqs[0].preferred_tool == ToolName.GRAPH_QUERY

    def test_topic_without_a_relationship_is_rerouted(self):
        sqs = ground_in_schema([self._graph("Which companies supply NVIDIA's foundries?")], _schema("HAS_CEO"))
        assert sqs[0].preferred_tool == ToolName.VECTOR_SEARCH

    def test_empty_graph_sends_everything_to_vector(self):
        sqs = ground_in_schema([self._graph("Who is the CEO of AMD?")], _schema())
        assert sqs[0].preferred_tool == ToolName.VECTOR_SEARCH

    def test_unknown_schema_leaves_routing_alone(self):
        sqs = ground_in_schema([self._graph("Who is the CEO of AMD?")], "schema unavailable")
        assert sqs[0].preferred_tool == ToolName.GRAPH_QUERY

    def test_parses_the_formatted_schema(self):
        assert schema_relationship_types(_schema("HAS_CEO", "BOARD_MEMBER")) == {"HAS_CEO", "BOARD_MEMBER"}
        assert schema_relationship_types(_schema()) == set()
        assert schema_relationship_types("no schema") is None

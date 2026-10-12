"""
Schema tool — fetches live Neo4j schema for query decomposition.

Pulls node labels, relationship types, properties, and actual
connection patterns from the database. Formats the schema into
a concise string for LLM prompt injection.
"""

from __future__ import annotations

from typing import Any, Dict

from app.graph.neo4j_client import neo4j_client
from app.models.graph import GraphSchema
from app.utils.logging import get_logger

logger = get_logger(__name__)


async def fetch_live_schema() -> GraphSchema:
    """Fetch the live graph schema from Neo4j.

    Returns:
        GraphSchema with node labels, relationship types,
        properties, and connection patterns.
    """
    raw_schema: Dict[str, Any] = await neo4j_client.get_schema()

    schema = GraphSchema(
        node_labels=raw_schema.get("node_labels", []),
        relationship_types=raw_schema.get("relationship_types", []),
        node_properties=raw_schema.get("node_properties", {}),
        relationship_properties=raw_schema.get("relationship_properties", {}),
        connection_patterns=raw_schema.get("connection_patterns", []),
        relationship_coverage=raw_schema.get("relationship_coverage", {}),
    )

    logger.info(
        "schema_fetched",
        node_labels=len(schema.node_labels),
        relationship_types=len(schema.relationship_types),
        connection_patterns=len(schema.connection_patterns),
    )
    return schema


# Relationships that carry sourced facts have twenty to thirty properties each (XBRL tag, member,
# fact id, accession number, …). The planner and the Cypher writer need the handful that say what
# the fact is; listing them all made the planner's prompt 15% longer and its plans worse.
MAX_LISTED_PROPERTIES = 10
_PROPERTY_ORDER = (
    "valid_from", "valid_to", "title", "interim", "fiscal_year", "period_end", "period_start", "concept", "value",
    "unit", "percent", "of", "detail", "label", "auditor_since", "quote", "source_document_id", "accession_number",
)


def _main_properties(props) -> str:
    """Up to MAX_LISTED_PROPERTIES property names — the ones that say what the fact is first — and how many more."""
    ranked = sorted(props, key=lambda p: (_PROPERTY_ORDER.index(p) if p in _PROPERTY_ORDER else len(_PROPERTY_ORDER), p))
    shown = sorted(ranked[:MAX_LISTED_PROPERTIES])
    more = len(ranked) - len(shown)
    return ", ".join(shown) + (f" (+{more} more, for provenance)" if more > 0 else "")


def format_schema_for_prompt(schema: GraphSchema) -> str:
    """Format the live graph schema into a concise string for LLM prompts.

    Produces a human-readable summary that the decomposition agent
    and Cypher generator can use to ground their outputs.
    Includes real node/relationship property names so the LLM never
    invents property names that don't exist in the database.

    Args:
        schema: GraphSchema instance from fetch_live_schema()

    Returns:
        Multi-line string describing the graph schema
    """
    lines: list[str] = []
    lines.append("=== LIVE KNOWLEDGE GRAPH SCHEMA ===")
    lines.append("")

    # Node labels
    if schema.node_labels:
        lines.append(f"Node Labels: {', '.join(schema.node_labels)}")
    else:
        lines.append("Node Labels: (none)")

    # Relationship types
    if schema.relationship_types:
        lines.append(f"Relationship Types: {', '.join(schema.relationship_types)}")
    else:
        lines.append("Relationship Types: (none)")

    # Node properties — emit real property keys, preventing hallucination
    if schema.node_properties:
        lines.append("")
        lines.append("Node Properties (ONLY these exist — never invent others):")
        for label, props in sorted(schema.node_properties.items()):
            if props:
                lines.append(f"  {label}: {', '.join(sorted(props))}")
    else:
        lines.append("")
        lines.append("Node Properties: (schema introspection unavailable — use only 'name' and 'id')")

    # Relationship properties — if any exist in the live graph
    if schema.relationship_properties:
        lines.append("")
        lines.append("Relationship Properties (ONLY these exist — never invent others):")
        for rel, props in sorted(schema.relationship_properties.items()):
            if props:
                lines.append(f"  {rel}: {_main_properties(props)}")

    # Connection patterns — the most important part for Cypher generation
    if schema.connection_patterns:
        lines.append("")
        lines.append("Connection Patterns (actual edges in the graph):")
        seen = set()
        for pattern in schema.connection_patterns:
            from_labels = pattern.get("from", [])
            rel_type = pattern.get("relationship", "")
            to_labels = pattern.get("to", [])

            from_str = ":".join(from_labels) if from_labels else "?"
            to_str = ":".join(to_labels) if to_labels else "?"
            key = f"(:{from_str})-[:{rel_type}]->(:{to_str})"

            if key not in seen:
                lines.append(f"  {key}")
                seen.add(key)

    # Coverage — which companies each relationship holds data for (omitted when unknown)
    if schema.relationship_types and schema.relationship_coverage:
        lines.append("")
        lines.append("Relationship Coverage (companies with data):")
        for rel in schema.relationship_types:
            tickers = schema.relationship_coverage.get(rel) or []
            lines.append(f"  {rel}: {', '.join(tickers) if tickers else '(none)'}")

    lines.append("")
    lines.append("=== END SCHEMA ===")
    return "\n".join(lines)

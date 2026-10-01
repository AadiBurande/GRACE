"""
Graph builder — populates Neo4j from extraction outputs.

Takes ExtractionOutput objects and writes them to Neo4j using
MERGE operations for idempotent upserts. Handles:
- Node creation with deduplication (deterministic entity IDs)
- Relationship creation with temporal properties
- Cross-document entity linking (same person across multiple filings)
- Index creation for fast traversal
- Schema constraints for data integrity
"""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path
from typing import Any, Optional

from app.graph.neo4j_client import Neo4jClient, neo4j_client
from app.models.graph import Entity, EntityType, ExtractionOutput, Relationship
from app.utils.logging import get_logger

logger = get_logger(__name__)

# ── Neo4j index/constraint setup ────────────────────────────────────────────

SCHEMA_SETUP_QUERIES = [
    # Uniqueness constraints
    "CREATE CONSTRAINT IF NOT EXISTS FOR (c:Company) REQUIRE c.id IS UNIQUE",
    "CREATE CONSTRAINT IF NOT EXISTS FOR (p:Person) REQUIRE p.id IS UNIQUE",
    "CREATE CONSTRAINT IF NOT EXISTS FOR (m:Metric) REQUIRE m.id IS UNIQUE",
    "CREATE CONSTRAINT IF NOT EXISTS FOR (d:Date) REQUIRE d.id IS UNIQUE",
    "CREATE CONSTRAINT IF NOT EXISTS FOR (doc:Document) REQUIRE doc.id IS UNIQUE",
    "CREATE CONSTRAINT IF NOT EXISTS FOR (f:Filing) REQUIRE f.id IS UNIQUE",

    # Indexes for common lookups
    "CREATE INDEX IF NOT EXISTS FOR (c:Company) ON (c.name)",
    "CREATE INDEX IF NOT EXISTS FOR (p:Person) ON (p.name)",
    "CREATE INDEX IF NOT EXISTS FOR (m:Metric) ON (m.name)",
    "CREATE INDEX IF NOT EXISTS FOR (doc:Document) ON (doc.document_id)",
]


async def setup_schema(client: Optional[Neo4jClient] = None) -> None:
    """Create Neo4j constraints and indexes.

    Should be called once at startup or before first graph population.
    All queries use IF NOT EXISTS — safe to re-run.
    """
    client = client or neo4j_client
    logger.info("neo4j_schema_setup_start")

    for query in SCHEMA_SETUP_QUERIES:
        try:
            await client.execute_write(query)
        except Exception as e:
            # Some constraints may fail in Community Edition — log and continue
            logger.warning("neo4j_schema_query_warning", query=query[:60], error=str(e))

    logger.info("neo4j_schema_setup_complete")


# ── Node creation ────────────────────────────────────────────────────────────

def _entity_to_cypher_label(entity_type: EntityType) -> str:
    """Map EntityType to Neo4j node label."""
    return entity_type.value  # "Company", "Person", "Metric", etc.


async def upsert_entity(
    client: Neo4jClient,
    entity: Entity,
    document_id: str = "",
) -> None:
    """MERGE an entity node into Neo4j.

    Uses deterministic entity.id so the same entity (e.g., "Jensen Huang")
    extracted from multiple documents maps to a single node.
    """
    label = _entity_to_cypher_label(entity.type)

    # Build properties dict
    props = {
        "id": entity.id,
        "name": entity.name,
        **{k: v for k, v in entity.properties.items() if isinstance(v, (str, int, float, bool))},
    }

    # Add document tracking (which documents mention this entity)
    query = f"""
    MERGE (n:{label} {{id: $id}})
    SET n.name = $name
    SET n += $properties
    WITH n
    FOREACH (_ IN CASE WHEN $document_id <> '' THEN [1] ELSE [] END |
        SET n.document_ids = COALESCE(n.document_ids, []) + 
            CASE WHEN NOT $document_id IN COALESCE(n.document_ids, []) 
                 THEN [$document_id] ELSE [] END
    )
    """

    await client.execute_write(query, {
        "id": entity.id,
        "name": entity.name,
        "properties": props,
        "document_id": document_id,
    })


async def upsert_relationship(
    client: Neo4jClient,
    relationship: Relationship,
    source_label: str = "Company",
    target_label: str = "Company",
) -> None:
    """MERGE a relationship into Neo4j with temporal properties.

    Uses source/target entity IDs for matching. Relationship type
    becomes the Neo4j edge type. Properties include confidence,
    temporal validity, and provenance.
    """
    rel_type = relationship.relationship.value

    # Build relationship properties
    rel_props: dict[str, Any] = {
        "confidence": relationship.confidence,
        "source_document": relationship.source_document,
        "filing_type": relationship.filing_type,
    }

    if relationship.valid_from:
        rel_props["valid_from"] = relationship.valid_from.isoformat()
    if relationship.valid_to:
        rel_props["valid_to"] = relationship.valid_to.isoformat()
    if relationship.page:
        rel_props["page"] = relationship.page

    # Add any extra properties
    for k, v in relationship.properties.items():
        if isinstance(v, (str, int, float, bool)):
            rel_props[k] = v

    # Dynamic query with relationship type
    # We match on entity IDs, not labels, because an entity could
    # have been created with any label
    query = f"""
    MATCH (source {{id: $source_id}})
    MATCH (target {{id: $target_id}})
    MERGE (source)-[r:{rel_type}]->(target)
    SET r += $properties
    """

    try:
        await client.execute_write(query, {
            "source_id": relationship.source,
            "target_id": relationship.target,
            "properties": rel_props,
        })
    except Exception as e:
        logger.warning(
            "relationship_upsert_warning",
            rel_type=rel_type,
            source=relationship.source,
            target=relationship.target,
            error=str(e),
        )


# ── Batch operations ─────────────────────────────────────────────────────────

async def batch_upsert_entities(
    client: Neo4jClient,
    entities: list[Entity],
    document_id: str = "",
) -> int:
    """Batch MERGE entities into Neo4j using UNWIND.

    Groups entities by type (label), then fires one UNWIND query per group.
    This replaces N individual MERGE calls with ~4 batched calls (one per
    entity type), cutting Neo4j round-trips by ~50-100×.

    Returns:
        Number of entities written
    """
    if not entities:
        return 0

    # Group entities by type for label-specific UNWIND queries
    from collections import defaultdict
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for entity in entities:
        label = _entity_to_cypher_label(entity.type)
        props = {
            "id": entity.id,
            "name": entity.name,
            **{k: v for k, v in entity.properties.items() if isinstance(v, (str, int, float, bool))},
        }
        groups[label].append({
            "id": entity.id,
            "name": entity.name,
            "properties": props,
            "document_id": document_id,
        })

    total_written = 0

    for label, entity_batch in groups.items():
        query = f"""
        UNWIND $entities AS e
        MERGE (n:{label} {{id: e.id}})
        SET n.name = e.name
        SET n += e.properties
        WITH n, e
        FOREACH (_ IN CASE WHEN e.document_id <> '' THEN [1] ELSE [] END |
            SET n.document_ids = COALESCE(n.document_ids, []) +
                CASE WHEN NOT e.document_id IN COALESCE(n.document_ids, [])
                     THEN [e.document_id] ELSE [] END
        )
        """
        try:
            await client.execute_write(query, {"entities": entity_batch})
            total_written += len(entity_batch)
            logger.info(
                "batch_entities_written",
                label=label,
                count=len(entity_batch),
            )
        except Exception as e:
            logger.warning(
                "batch_entity_upsert_error",
                label=label,
                count=len(entity_batch),
                error=str(e),
            )
            # Fallback: try one-by-one for this group
            for entity_data in entity_batch:
                try:
                    fallback_query = f"""
                    MERGE (n:{label} {{id: $id}})
                    SET n.name = $name
                    SET n += $properties
                    """
                    await client.execute_write(fallback_query, entity_data)
                    total_written += 1
                except Exception:
                    pass

    return total_written


async def batch_upsert_relationships(
    client: Neo4jClient,
    relationships: list[Relationship],
) -> int:
    """Batch MERGE relationships into Neo4j using UNWIND.

    Groups relationships by type, then fires one UNWIND query per type.
    Neo4j requires relationship types as literal strings in Cypher,
    so we must group and template them.

    Returns:
        Number of relationships written
    """
    if not relationships:
        return 0

    # Group relationships by type
    from collections import defaultdict
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for rel in relationships:
        rel_type = rel.relationship.value
        rel_props: dict[str, Any] = {
            "confidence": rel.confidence,
            "source_document": rel.source_document,
            "filing_type": rel.filing_type,
        }
        if rel.valid_from:
            rel_props["valid_from"] = rel.valid_from.isoformat()
        if rel.valid_to:
            rel_props["valid_to"] = rel.valid_to.isoformat()
        if rel.page:
            rel_props["page"] = rel.page
        for k, v in rel.properties.items():
            if isinstance(v, (str, int, float, bool)):
                rel_props[k] = v

        groups[rel_type].append({
            "source_id": rel.source,
            "target_id": rel.target,
            "properties": rel_props,
        })

    total_written = 0

    for rel_type, rel_batch in groups.items():
        query = f"""
        UNWIND $rels AS r
        MATCH (source {{id: r.source_id}})
        MATCH (target {{id: r.target_id}})
        MERGE (source)-[rel:{rel_type}]->(target)
        SET rel += r.properties
        """
        try:
            await client.execute_write(query, {"rels": rel_batch})
            total_written += len(rel_batch)
            logger.info(
                "batch_relationships_written",
                rel_type=rel_type,
                count=len(rel_batch),
            )
        except Exception as e:
            logger.warning(
                "batch_relationship_upsert_error",
                rel_type=rel_type,
                count=len(rel_batch),
                error=str(e),
            )
            # Fallback: try one-by-one for this group
            for rel_data in rel_batch:
                try:
                    fallback_query = f"""
                    MATCH (source {{id: $source_id}})
                    MATCH (target {{id: $target_id}})
                    MERGE (source)-[rel:{rel_type}]->(target)
                    SET rel += $properties
                    """
                    await client.execute_write(fallback_query, rel_data)
                    total_written += 1
                except Exception:
                    pass

    return total_written


async def write_extraction_to_graph(
    extraction: ExtractionOutput,
    client: Optional[Neo4jClient] = None,
) -> dict[str, int]:
    """Write a single ExtractionOutput to Neo4j (legacy one-by-one method).

    Kept for backward compatibility with API routes.
    For bulk document builds, use build_graph_for_document() which uses
    batched UNWIND queries for much better performance.
    """
    client = client or neo4j_client

    entities_written = 0
    for entity in extraction.entities:
        try:
            await upsert_entity(client, entity, extraction.document_id)
            entities_written += 1
        except Exception as e:
            logger.warning(
                "entity_upsert_error",
                entity_name=entity.name,
                error=str(e),
            )

    if extraction.document_id:
        try:
            await client.execute_write(
                """
                MERGE (d:Document {id: $doc_id})
                SET d.document_id = $doc_id, d.section = $section
                """,
                {"doc_id": extraction.document_id, "section": extraction.section},
            )
        except Exception as e:
            logger.warning("document_node_error", error=str(e))

    rels_written = 0
    for rel in extraction.relationships:
        try:
            await upsert_relationship(client, rel)
            rels_written += 1
        except Exception as e:
            logger.warning(
                "relationship_write_error",
                rel_type=rel.relationship.value,
                error=str(e),
            )

    return {"entities": entities_written, "relationships": rels_written}


async def build_graph_for_document(
    extractions: list[ExtractionOutput],
    document_id: str,
    client: Optional[Neo4jClient] = None,
) -> dict[str, int]:
    """Write all extractions for a document to Neo4j using batched UNWIND.

    Collects ALL entities and relationships across all chunk extractions
    first, then writes them in bulk — one UNWIND query per entity type
    and one per relationship type. This reduces ~400+ individual Neo4j
    round-trips to ~10 batched queries.

    Args:
        extractions: List of ExtractionOutput from entity_extractor
        document_id: Document ID for logging
        client: Optional Neo4j client

    Returns:
        Aggregate counts
    """
    client = client or neo4j_client

    # ── Collect all entities and relationships across chunks ──────────
    all_entities: list[Entity] = []
    all_relationships: list[Relationship] = []

    for extraction in extractions:
        all_entities.extend(extraction.entities)
        all_relationships.extend(extraction.relationships)

    logger.info(
        "batch_graph_write_start",
        document_id=document_id,
        total_entities=len(all_entities),
        total_relationships=len(all_relationships),
    )

    # ── 1. Batch write document node ─────────────────────────────────
    if document_id:
        try:
            await client.execute_write(
                """
                MERGE (d:Document {id: $doc_id})
                SET d.document_id = $doc_id
                """,
                {"doc_id": document_id},
            )
        except Exception as e:
            logger.warning("document_node_error", error=str(e))

    # ── 2. Batch write all entities (grouped by type) ────────────────
    total_entities = await batch_upsert_entities(
        client, all_entities, document_id
    )

    # ── 3. Batch write all relationships (grouped by type) ───────────
    total_rels = await batch_upsert_relationships(
        client, all_relationships
    )

    logger.info(
        "graph_built_for_document",
        document_id=document_id,
        total_entities=total_entities,
        total_relationships=total_rels,
    )

    return {"entities": total_entities, "relationships": total_rels}


async def get_graph_stats(client: Optional[Neo4jClient] = None) -> dict[str, Any]:
    """Get current graph statistics from Neo4j."""
    client = client or neo4j_client

    stats: dict[str, Any] = {}

    try:
        # Node counts by label
        labels = await client.execute_read("CALL db.labels()")
        for label_rec in labels:
            label = label_rec.get("label", "")
            if label:
                count_result = await client.execute_read(
                    f"MATCH (n:{label}) RETURN count(n) as count"
                )
                stats[f"nodes_{label.lower()}"] = count_result[0].get("count", 0) if count_result else 0

        # Relationship counts by type
        rel_types = await client.execute_read("CALL db.relationshipTypes()")
        for rt_rec in rel_types:
            rt = rt_rec.get("relationshipType", "")
            if rt:
                count_result = await client.execute_read(
                    f"MATCH ()-[r:{rt}]->() RETURN count(r) as count"
                )
                stats[f"rels_{rt.lower()}"] = count_result[0].get("count", 0) if count_result else 0

        # Total counts
        total_nodes = await client.execute_read("MATCH (n) RETURN count(n) as count")
        total_rels = await client.execute_read("MATCH ()-[r]->() RETURN count(r) as count")
        stats["total_nodes"] = total_nodes[0].get("count", 0) if total_nodes else 0
        stats["total_relationships"] = total_rels[0].get("count", 0) if total_rels else 0

    except Exception as e:
        logger.error("graph_stats_error", error=str(e))

    return stats

"""
Entity extractor — LLM-based NER with Pydantic validation.

Extracts entities (Company, Person, Metric, Product) and relationships
(HAS_CEO, BOARD_MEMBER, COMPETITOR_OF, REPORTED_REVENUE, etc.) from
chunked SEC filing text using structured LLM output.

Key design decisions:
- Uses generate_structured() so every extraction is Pydantic-validated
  BEFORE it reaches Neo4j — malformed LLM output never hits the DB
- Processes parent chunks (large context) not children (too small for NER)
- Batch-processes with rate limiting to stay within VRAM on RTX 4050
- Company-agnostic: prompts extract entities from text, nothing hardcoded
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.llm.provider import get_llm_provider, LLMProvider
from app.models.graph import (
    Entity, EntityType, ExtractionOutput,
    Relationship, RelationshipType,
)
from app.utils.ids import generate_entity_id
from app.utils.logging import get_logger

logger = get_logger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────
# IMPORTANT: Ollama processes ONE request at a time on a single GPU.
# Concurrent requests just queue up and cause timeouts.
# Process sequentially for RTX 4050 (6GB VRAM).
EXTRACTION_BATCH_SIZE = 1       # Sequential — one chunk at a time
EXTRACTION_DELAY = 0.1          # 100ms between chunks
MAX_RETRIES = 2                 # Retry on LLM output validation failure
CHUNK_TEXT_LIMIT = 2500         # Max chars to send to LLM (concise = fast + fits in VRAM)


def is_informative_chunk(text: str) -> bool:
    """Check if chunk text has meaningful narrative text for NER extraction.
    
    Filters out raw XBRL tag dumps, numeric-only tables, and legal preamble boilerplate.
    """
    if not text or len(text.strip()) < 150:
        return False

    # Check for XBRL tag soup (e.g. us-gaap:, xbrli:, repeated CIK, fasb.org, iso4217:)
    xbrl_indicators = ["us-gaap:", "xbrli:", "fasb.org", "iso4217:", "srt:"]
    xbrl_hits = sum(text.count(ind) for ind in xbrl_indicators)
    if xbrl_hits >= 3:
        return False

    # Check ratio of alphabetic characters (prose should be mostly letters)
    alpha_count = sum(c.isalpha() for c in text)
    if (alpha_count / len(text)) < 0.55:
        return False

    # Check word count
    words = text.split()
    if len(words) < 30:
        return False

    return True


# ── Extraction prompt ────────────────────────────────────────────────────────

ENTITY_EXTRACTION_SYSTEM = """You are a financial document analysis expert. 
Extract entities and relationships from SEC filing text.
Be precise — only extract information explicitly stated in the text.
Do NOT infer or hallucinate relationships not supported by the text."""

ENTITY_EXTRACTION_PROMPT = """Analyze this SEC filing text and extract all entities and relationships.

DOCUMENT CONTEXT:
- Company: {company}
- Filing Type: {filing_type}
- Section: {section}
- Document ID: {document_id}

TEXT TO ANALYZE:
---
{text}
---

ENTITY TYPES to extract:
- Company: Any company mentioned (the filing company + competitors, partners, customers, suppliers)
- Person: Named individuals (executives, board members, officers)
- Metric: Financial metrics with values (revenue, net income, margins, headcount)
- Date: Specific dates or time periods mentioned

RELATIONSHIP TYPES to extract:
- HAS_CEO: Company → Person (CEO/President relationship)
- HAS_EXECUTIVE: Company → Person (CFO, CTO, COO, SVP, or other named executive)
- BOARD_MEMBER: Company → Person (board director/member)
- COMPETITOR_OF: Company → Company (competitive relationship)
- REPORTED_REVENUE: Company → Metric (revenue figures)
- REPORTED_METRIC: Company → Metric (any financial metric)
- SUPPLIES: Company → Company (supply chain relationship)
- CUSTOMER_OF: Company → Company (customer relationship)
- ACQUIRED: Company → Company (acquisition or merger)
- PARTNER_OF: Company → Company (partnership, joint venture, collaboration)
- AUDITED_BY: Company → Company (audit relationship)
- HAS_RISK: Company → Company/Metric (risk exposure)

RULES:
1. Extract the top 5 to 10 most prominent entities and direct relationships between them
2. Only extract entities and relationships explicitly stated in the text
3. For metrics, include the value and time period in the entity name (e.g., "Revenue $26.0B FY2024")
4. Set confidence between 0.0 and 1.0 based on how explicitly the information is stated
5. Use entity names consistently (e.g., always "NVIDIA Corporation" not sometimes "NVIDIA")
6. For board members, extract their role/title in the relationship properties
7. Do NOT extract generic common nouns as entities

Return a JSON object with "entities" and "relationships" arrays."""


# ── Lightweight extraction model for LLM output ─────────────────────────────
# Simpler than full graph models to make LLM output more reliable

class ExtractedEntity(BaseModel):
    """Entity extracted by the LLM."""
    name: str = Field(..., description="Entity name")
    type: str = Field(..., description="Entity type: Company, Person, Metric, or Date")
    properties: dict = Field(default_factory=dict, description="Additional properties like title, value, period")


class ExtractedRelationship(BaseModel):
    """Relationship extracted by the LLM."""
    source_name: str = Field(..., description="Source entity name")
    relationship: str = Field(..., description="Relationship type")
    target_name: str = Field(..., description="Target entity name")
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    properties: dict = Field(default_factory=dict, description="Additional properties")


class ExtractionResult(BaseModel):
    """LLM extraction output — validated before graph insertion."""
    entities: list[ExtractedEntity] = Field(default_factory=list)
    relationships: list[ExtractedRelationship] = Field(default_factory=list)


def normalize_entity_type(raw_type: str) -> EntityType:
    """Map LLM-output entity type strings to our EntityType enum."""
    mapping = {
        "company": EntityType.COMPANY,
        "person": EntityType.PERSON,
        "metric": EntityType.METRIC,
        "date": EntityType.DATE,
        "document": EntityType.DOCUMENT,
        "filing": EntityType.FILING,
        "section": EntityType.SECTION,
    }
    return mapping.get(raw_type.lower().strip(), EntityType.COMPANY)


def normalize_relationship_type(raw_type: str) -> Optional[RelationshipType]:
    """Map LLM-output relationship strings to RelationshipType enum.

    Uses a comprehensive alias table so the LLM's creative naming
    (e.g. HAS_CFO, ACQUIRED, AUDITED_FINANCIAL_STATEMENTS) maps to
    our bounded enum instead of being silently dropped.
    """
    mapping = {
        # ── CEO / Executive leadership ──────────────────────────
        "has_ceo": RelationshipType.HAS_CEO,
        "ceo_of": RelationshipType.HAS_CEO,
        "has_cfo": RelationshipType.HAS_EXECUTIVE,
        "has_cto": RelationshipType.HAS_EXECUTIVE,
        "has_coo": RelationshipType.HAS_EXECUTIVE,
        "has_executive": RelationshipType.HAS_EXECUTIVE,
        "executive_of": RelationshipType.HAS_EXECUTIVE,
        "led_by": RelationshipType.HAS_CEO,
        "leads": RelationshipType.HAS_CEO,

        # ── Board membership ───────────────────────────────────
        "board_member": RelationshipType.BOARD_MEMBER,
        "director_of": RelationshipType.BOARD_MEMBER,
        "board_director": RelationshipType.BOARD_MEMBER,
        "member_of_board": RelationshipType.BOARD_MEMBER,
        "chairman_of": RelationshipType.BOARD_MEMBER,
        "serves_on_board": RelationshipType.BOARD_MEMBER,

        # ── Competition ────────────────────────────────────────
        "competitor_of": RelationshipType.COMPETITOR_OF,
        "competes_with": RelationshipType.COMPETITOR_OF,

        # ── Revenue / financial metrics ────────────────────────
        "reported_revenue": RelationshipType.REPORTED_REVENUE,
        "reported_metric": RelationshipType.REPORTED_METRIC,
        "has_metric": RelationshipType.REPORTED_METRIC,
        "has_debt": RelationshipType.REPORTED_METRIC,
        "has_credit_line": RelationshipType.REPORTED_METRIC,
        "has_commitment": RelationshipType.REPORTED_METRIC,
        "generated_revenue": RelationshipType.REPORTED_REVENUE,

        # ── Supply chain ───────────────────────────────────────
        "supplies": RelationshipType.SUPPLIES,
        "supplier_of": RelationshipType.SUPPLIES,
        "supplied_by": RelationshipType.SUPPLIES,
        "manufactures_for": RelationshipType.SUPPLIES,
        "fabricates_for": RelationshipType.SUPPLIES,

        # ── Customer relationships ─────────────────────────────
        "customer_of": RelationshipType.CUSTOMER_OF,
        "sells_to": RelationshipType.CUSTOMER_OF,
        "sold": RelationshipType.CUSTOMER_OF,
        "sold_to": RelationshipType.CUSTOMER_OF,
        "delivers": RelationshipType.CUSTOMER_OF,
        "offers": RelationshipType.CUSTOMER_OF,
        "paid": RelationshipType.CUSTOMER_OF,
        "received": RelationshipType.CUSTOMER_OF,

        # ── M&A / ownership ───────────────────────────────────
        "acquired": RelationshipType.ACQUIRED,
        "acquired_by": RelationshipType.ACQUIRED,
        "merged_with": RelationshipType.ACQUIRED,
        "purchased": RelationshipType.ACQUIRED,
        "entered_into_product_purchase_agreement": RelationshipType.PARTNER_OF,

        # ── Partnerships / collaboration ───────────────────────
        "partner_of": RelationshipType.PARTNER_OF,
        "partners_with": RelationshipType.PARTNER_OF,
        "collaborates_with": RelationshipType.PARTNER_OF,
        "joint_venture_with": RelationshipType.PARTNER_OF,
        "invested_in": RelationshipType.PARTNER_OF,

        # ── Audit / legal ─────────────────────────────────────
        "audited_by": RelationshipType.AUDITED_BY,
        "audited_financial_statements": RelationshipType.AUDITED_BY,
        "audited_internal_control": RelationshipType.AUDITED_BY,
        "auditor_of": RelationshipType.AUDITED_BY,

        # ── Risk ──────────────────────────────────────────────
        "has_risk": RelationshipType.HAS_RISK,
        "affects": RelationshipType.HAS_RISK,
        "exposed_to": RelationshipType.HAS_RISK,
        "covers": RelationshipType.HAS_RISK,

        # ── Document / reference ──────────────────────────────
        "mentioned_in": RelationshipType.MENTIONED_IN,
        "filed_on": RelationshipType.FILED_ON,
        "drives_innovation": RelationshipType.REPORTED_METRIC,
    }
    return mapping.get(raw_type.lower().strip())


def convert_to_graph_models(
    result: ExtractionResult,
    document_id: str,
    section: str,
    filing_type: str,
) -> ExtractionOutput:
    """Convert LLM extraction result to typed graph models.

    Creates deterministic entity IDs so the same entity across
    different chunks/documents maps to the same Neo4j node.
    """
    # Build entity name → Entity mapping
    entity_map: dict[str, Entity] = {}

    for ext_entity in result.entities:
        entity_type = normalize_entity_type(ext_entity.type)
        entity_id = generate_entity_id(entity_type.value, ext_entity.name)
        entity = Entity(
            id=entity_id,
            type=entity_type,
            name=ext_entity.name.strip(),
            properties=ext_entity.properties,
        )
        entity_map[ext_entity.name.strip()] = entity

    # Build relationships
    relationships: list[Relationship] = []
    for ext_rel in result.relationships:
        rel_type = normalize_relationship_type(ext_rel.relationship)
        if rel_type is None:
            logger.warning(
                "unknown_relationship_type",
                raw_type=ext_rel.relationship,
                source=ext_rel.source_name,
                target=ext_rel.target_name,
            )
            continue

        # Look up entity IDs (create if entity wasn't extracted separately)
        source_entity = entity_map.get(ext_rel.source_name.strip())
        target_entity = entity_map.get(ext_rel.target_name.strip())

        if not source_entity:
            source_id = generate_entity_id("Company", ext_rel.source_name)
            source_entity = Entity(
                id=source_id,
                type=EntityType.COMPANY,
                name=ext_rel.source_name.strip(),
            )
            entity_map[ext_rel.source_name.strip()] = source_entity

        if not target_entity:
            target_id = generate_entity_id("Company", ext_rel.target_name)
            target_entity = Entity(
                id=target_id,
                type=EntityType.COMPANY,
                name=ext_rel.target_name.strip(),
            )
            entity_map[ext_rel.target_name.strip()] = target_entity

        relationships.append(Relationship(
            source=source_entity.id,
            relationship=rel_type,
            target=target_entity.id,
            confidence=ext_rel.confidence,
            source_document=document_id,
            filing_type=filing_type,
            properties=ext_rel.properties,
        ))

    return ExtractionOutput(
        entities=list(entity_map.values()),
        relationships=relationships,
        document_id=document_id,
        section=section,
    )


async def extract_from_chunk(
    text: str,
    document_id: str,
    section: str,
    company: str,
    filing_type: str,
    llm: Optional[LLMProvider] = None,
) -> ExtractionOutput:
    """Extract entities and relationships from a single text chunk.

    Args:
        text: The chunk text to analyze
        document_id: Parent document ID for provenance
        section: SEC filing section name
        company: Company name for context
        filing_type: 10-K or DEF-14A
        llm: Optional LLM provider instance (creates one if not passed)

    Returns:
        ExtractionOutput with typed entities and relationships
    """
    if llm is None:
        llm = get_llm_provider()

    prompt = ENTITY_EXTRACTION_PROMPT.format(
        company=company,
        filing_type=filing_type,
        section=section,
        document_id=document_id,
        text=text[:CHUNK_TEXT_LIMIT],  # Truncate for speed + reliability
    )

    try:
        result = await llm.generate_structured(
            prompt=prompt,
            output_model=ExtractionResult,
            system_prompt=ENTITY_EXTRACTION_SYSTEM,
            temperature=0.0,
            max_tokens=2048,
        )

        # Convert to typed graph models
        output = convert_to_graph_models(
            result=result,
            document_id=document_id,
            section=section,
            filing_type=filing_type,
        )

        logger.info(
            "chunk_extracted",
            document_id=document_id,
            section=section,
            entities=len(output.entities),
            relationships=len(output.relationships),
        )
        return output

    except Exception as e:
        error_msg = f"{type(e).__name__}: {e!r}"
        logger.error(
            "chunk_extraction_error",
            document_id=document_id,
            section=section,
            error=error_msg,
        )
        # Return empty output on failure — don't crash the pipeline
        return ExtractionOutput(document_id=document_id, section=section)


async def extract_from_document(
    chunks_dir: Path,
    document_id: str,
    company: str,
    filing_type: str,
    force: bool = False,
) -> list[ExtractionOutput]:
    """Extract entities from all parent chunks of a document with caching & filtering.

    Args:
        chunks_dir: Path to the document's chunks directory
        document_id: Document ID
        company: Company name
        filing_type: 10-K or DEF-14A
        force: If True, bypass and overwrite cache

    Returns:
        List of ExtractionOutput, one per processed chunk
    """
    chunks_file = chunks_dir / "chunks.json"
    if not chunks_file.exists():
        logger.warning("no_chunks_file", document_id=document_id, path=str(chunks_file))
        return []

    all_chunks = json.loads(chunks_file.read_text())

    # Only process parent chunks (they have full context for NER)
    parent_chunks = [c for c in all_chunks if c.get("is_parent", False)]

    # Load persistent chunk cache if available
    cache_file = chunks_dir / "extraction_cache.json"
    cached_data: dict[str, dict] = {}
    if force and cache_file.exists():
        try:
            cache_file.unlink()
        except Exception:
            pass
    elif cache_file.exists():
        try:
            cached_data = json.loads(cache_file.read_text())
        except Exception:
            cached_data = {}

    logger.info(
        "document_extraction_start",
        document_id=document_id,
        total_chunks=len(all_chunks),
        parent_chunks=len(parent_chunks),
        cached_chunks=len(cached_data),
    )

    llm = get_llm_provider()
    outputs: list[ExtractionOutput] = []

    for i, chunk in enumerate(parent_chunks):
        chunk_id = chunk.get("chunk_id", f"chunk_{i}")
        section = chunk.get("section", "Unknown")

        # 1. Check cache first
        if chunk_id in cached_data:
            c_entry = cached_data[chunk_id]
            ents = [
                Entity(
                    id=e["id"],
                    type=EntityType(e["type"]),
                    name=e["name"],
                    properties=e.get("properties", {}),
                )
                for e in c_entry.get("entities", [])
            ]
            rels = [
                Relationship(
                    source=r["source"],
                    relationship=RelationshipType(r["relationship"]),
                    target=r["target"],
                    confidence=r.get("confidence", 0.8),
                    source_document=r.get("source_document", document_id),
                    filing_type=r.get("filing_type", filing_type),
                    properties=r.get("properties", {}),
                )
                for r in c_entry.get("relationships", [])
            ]
            cached_output = ExtractionOutput(
                entities=ents,
                relationships=rels,
                document_id=document_id,
                section=section,
            )
            outputs.append(cached_output)
            print(f"      [{i+1}/{len(parent_chunks)}] {section[:35]}... ⚡ cached ({len(ents)}E {len(rels)}R)")
            continue

        # 2. Check if chunk is informative (not raw XBRL/metadata)
        if not is_informative_chunk(chunk.get("text", "")):
            empty_output = ExtractionOutput(document_id=document_id, section=section)
            outputs.append(empty_output)
            cached_data[chunk_id] = {
                "document_id": document_id,
                "section": section,
                "entities": [],
                "relationships": [],
                "skipped": True,
            }
            try:
                cache_file.write_text(json.dumps(cached_data, indent=2, default=str))
            except Exception:
                pass
            print(f"      [{i+1}/{len(parent_chunks)}] {section[:35]}... ⏭️ skipped (metadata)")
            continue

        # 3. Call LLM for extraction
        logger.info(
            "extracting_chunk",
            chunk_index=i + 1,
            total=len(parent_chunks),
            section=section,
        )
        print(f"      [{i+1}/{len(parent_chunks)}] {section[:35]}...", end="", flush=True)

        try:
            result = await extract_from_chunk(
                text=chunk["text"],
                document_id=document_id,
                section=section,
                company=company,
                filing_type=filing_type,
                llm=llm,
            )
            outputs.append(result)
            ents = len(result.entities)
            rels = len(result.relationships)
            print(f" ✅ {ents}E {rels}R")

            # Persist to cache
            cached_data[chunk_id] = {
                "document_id": document_id,
                "section": section,
                "entities": [
                    {"id": e.id, "type": e.type.value, "name": e.name, "properties": e.properties}
                    for e in result.entities
                ],
                "relationships": [
                    {
                        "source": r.source,
                        "relationship": r.relationship.value,
                        "target": r.target,
                        "confidence": r.confidence,
                        "source_document": r.source_document,
                        "filing_type": r.filing_type,
                        "properties": r.properties,
                    }
                    for r in result.relationships
                ],
            }
            try:
                cache_file.write_text(json.dumps(cached_data, indent=2, default=str))
            except Exception:
                pass

        except Exception as e:
            logger.error("chunk_extraction_error", error=f"{type(e).__name__}: {e!r}")
            print(f" ❌ {type(e).__name__}")
            outputs.append(ExtractionOutput(document_id=document_id, section=section))

        # Rate limit between sequential calls
        if i + EXTRACTION_BATCH_SIZE < len(parent_chunks):
            await asyncio.sleep(EXTRACTION_DELAY)

    # Aggregate stats
    total_entities = sum(len(o.entities) for o in outputs)
    total_rels = sum(len(o.relationships) for o in outputs)

    logger.info(
        "document_extraction_complete",
        document_id=document_id,
        chunks_processed=len(outputs),
        total_entities=total_entities,
        total_relationships=total_rels,
    )

    return outputs

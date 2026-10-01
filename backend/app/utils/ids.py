"""
ID generation utilities — deterministic, prefixed identifiers.

Every entity in the system (documents, chunks, entities, sources) gets
a unique, human-readable ID with a type prefix for quick identification
in logs and traces.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone


def generate_id(prefix: str = "") -> str:
    """Generate a unique ID with an optional prefix.

    Examples:
        generate_id("DOC")  -> "DOC-a1b2c3d4"
        generate_id("CH")   -> "CH-e5f6g7h8"
        generate_id()       -> "a1b2c3d4"
    """
    short_uuid = uuid.uuid4().hex[:8]
    if prefix:
        return f"{prefix}-{short_uuid}"
    return short_uuid


def deterministic_id(prefix: str, *components: str) -> str:
    """Generate a deterministic ID from content components.

    Same inputs always produce the same ID — used for deduplication
    (e.g., same document ingested twice should get the same document_id).

    Examples:
        deterministic_id("DOC", "NVDA", "10-K", "2024")
        -> "DOC-7f3a2b1c"
    """
    content = "|".join(str(c) for c in components)
    hash_hex = hashlib.sha256(content.encode()).hexdigest()[:8]
    return f"{prefix}-{hash_hex}"


def generate_document_id(company: str, filing_type: str, fiscal_year: str) -> str:
    """Generate a deterministic document ID."""
    return deterministic_id("DOC", company, filing_type, fiscal_year)


def generate_chunk_id(document_id: str, section: str, chunk_index: int) -> str:
    """Generate a deterministic chunk ID."""
    return deterministic_id("CH", document_id, section, str(chunk_index))


def generate_entity_id(entity_type: str, name: str) -> str:
    """Generate a deterministic entity ID."""
    return deterministic_id("ENT", entity_type, name.lower().strip())


def generate_source_id() -> str:
    """Generate a unique source/provenance ID."""
    return generate_id("SRC")


def generate_query_id() -> str:
    """Generate a unique query ID with timestamp prefix."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    short_uuid = uuid.uuid4().hex[:6]
    return f"Q-{ts}-{short_uuid}"

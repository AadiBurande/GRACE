"""
Provenance tracker — resolves evidence into source records for citation.

Synthesis cites evidence by stable registry IDs (E1, E2, …). This module
turns that registry into one source record per ID, in the three
source_type shapes from the data contract (text_chunk,
graph_relationship, chart), enriched with what the Evidence Drawer shows:
chunk text, section and pages, the Cypher and result rows behind graph
evidence, and the image URL for chart assets.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config.settings import settings

_SOURCE_TYPE_BY_TOOL = {
    "vector": "text_chunk",
    "graph": "graph_relationship",
    "vision": "chart",
}

# "  1. supplier: TSMC, client: NVIDIA Corporation" → [("supplier","TSMC"), ("client","NVIDIA Corporation")]
_ROW_PREFIX = re.compile(r"^\s*\d+\.\s*")
_ROW_FIELD = re.compile(r"(\w+): (.*?)(?=, \w+: |$)")
# First relationship type in a Cypher pattern: -[:SUPPLIES]-> or -[r:HAS_CEO|BOARD_MEMBER]-
# "from 2025-01-31 to 2025-03-27" / "from 2025-03-27 to the latest filing" (graph evidence text);
# "from 2025-03-28 through 2026-04-03" for a company whose filings stop at a known event
_FILING_DATES = re.compile(r"from (\S+)(?: (to|through) (.+))?$")
_CYPHER_REL = re.compile(r"\[\s*\w*\s*:\s*([A-Z_][A-Z0-9_|]*)")


def _graph_rows(text: str) -> List[Dict[str, str]]:
    rows = []
    for line in text.splitlines():
        line = _ROW_PREFIX.sub("", line.strip())
        if not line or line.startswith(("Found ", "Note:")):
            continue
        fields = dict(_ROW_FIELD.findall(line))
        if fields:
            rows.append(fields)
    return rows


def _image_url(asset_id: str, document_id: str) -> Optional[str]:
    """URL (under the backend's /images mount) for an extracted asset, if on disk."""
    if not asset_id:
        return None
    images_root = settings.images_path
    search_dirs: List[Path] = [images_root / document_id] if document_id else []
    if not search_dirs and images_root.exists():
        search_dirs = [d for d in images_root.iterdir() if d.is_dir()]
    for doc_dir in search_dirs:
        for img in doc_dir.glob(f"{asset_id}*.png"):
            rel = Path(img).relative_to(images_root).as_posix()
            return f"/images/{rel}"
    return None


def _null_to_none(value: Optional[str]) -> Optional[str]:
    """Graph rows are parsed from text, where a missing value reads 'None' or 'null'."""
    if value is None or value.strip() in ("", "None", "null"):
        return None
    return value.strip()


def build_source_records(evidence_registry: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build one resolvable source record per evidence registry item."""
    records: List[Dict[str, Any]] = []
    for item in evidence_registry:
        tool = item.get("tool", "vector")
        source_type = _SOURCE_TYPE_BY_TOOL.get(tool, "text_chunk")
        record: Dict[str, Any] = {
            "source_id": item.get("evidence_id", ""),
            "source_type": source_type,
            "tool": tool,
            "document_id": item.get("document_id", ""),
            "page": item.get("page_start", 0) or 0,
            "page_end": item.get("page_end", 0) or 0,
            "section": item.get("section", ""),
            "filing_type": item.get("filing_type", ""),
            "chunk_id": item.get("chunk_id") or None,
            "text": item.get("text", ""),
            "similarity": item.get("similarity", 0.0),
            "sub_question_id": item.get("sub_question_id", ""),
        }

        if source_type == "graph_relationship":
            rows = _graph_rows(record["text"])
            cypher = item.get("cypher", "")
            rel_match = _CYPHER_REL.search(cypher) if cypher else None
            record["cypher"] = cypher
            record["rows"] = rows
            node_ids: List[str] = list(rows[0].values())[:2] if rows else []
            record["node_ids"] = node_ids
            record["relationship"] = rel_match.group(1).split("|")[0] if rel_match else None
            # Temporal edges: a single-row result carries one interval of filing dates — the
            # fact was reported in filings from valid_from to valid_to (None = still reported).
            # Multi-row results show the dates per row instead. Older saved runs used the raw keys.
            row = rows[0] if len(rows) == 1 else {}
            dates = _FILING_DATES.match(row.get("reported_in_filings", ""))
            if dates:
                record["valid_from"] = _null_to_none(dates.group(1))
                until = _null_to_none(dates.group(3))
                if dates.group(2) == "through":
                    # still reported in the company's last filing: open, with the date it is known through
                    record["valid_to"], record["valid_through"] = None, until
                else:
                    record["valid_to"] = None if until and until.startswith("the latest filing") else until
            elif "valid_from" in row:
                record["valid_from"] = _null_to_none(row.get("valid_from"))
                record["valid_to"] = _null_to_none(row.get("valid_to"))
            source_docs = {r.get("source_document_id") for r in rows if _null_to_none(r.get("source_document_id"))}
            if len(source_docs) == 1:
                record["document_id"] = source_docs.pop()

        if source_type == "chart":
            asset_id = item.get("asset_id", "")
            record["asset_id"] = asset_id
            record["image_url"] = _image_url(asset_id, record["document_id"])

        records.append(record)
    return records

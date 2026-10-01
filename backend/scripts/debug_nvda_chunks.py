"""
Diagnostic: check NVDA Item 1A Risk Factors chunks text
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.vector.chroma_client import chroma_client


def main():
    chroma_client.connect()
    collection = chroma_client.get_or_create_collection()

    results = collection.get(
        where={
            "$and": [
                {"document_id": {"$eq": "DOC-NVDA-10-K-2025"}},
                {"section": {"$eq": "Item 1A Risk Factors"}},
            ]
        },
        include=["documents", "metadatas"],
        limit=20,
    )
    docs = results.get("documents", [])
    metas = results.get("metadatas", [])
    print(f"Total Item 1A chunks fetched: {len(docs)}")

    supply_chain_chunks = []
    for doc, meta in zip(docs, metas):
        if any(w in doc.lower() for w in ["supplier", "manufactur", "foundry", "tsmc", "supply chain"]):
            supply_chain_chunks.append((doc, meta))

    print(f"Chunks mentioning suppliers/manufacturing/foundry: {len(supply_chain_chunks)}")
    for doc, meta in supply_chain_chunks[:3]:
        print(f"\n--- Page {meta.get('page_start')} (chunk_id: {meta.get('parent_chunk_id')}) ---")
        print(doc[:500])


if __name__ == "__main__":
    main()

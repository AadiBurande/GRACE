"""
Diagnostic: search NVDA 10-K chunks for supply chain / foundry / concentration risks.
"""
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
        limit=200,
    )
    docs = results.get("documents", [])
    metas = results.get("metadatas", [])
    print(f"Total NVDA 2025 Item 1A chunks: {len(docs)}")

    keywords = ["supplier", "supply", "foundry", "tsmc", "manufacturing", "single", "sole", "concentrat"]
    matches = []
    for i, (doc, meta) in enumerate(zip(docs, metas)):
        hits = [k for k in keywords if k in doc.lower()]
        if len(hits) >= 2:
            matches.append((len(hits), hits, doc, meta, i))

    matches.sort(key=lambda x: -x[0])
    print(f"Found {len(matches)} matching chunks in NVDA 2025 Item 1A:")
    for score, hits, doc, meta, idx in matches[:5]:
        print(f"\n--- Chunk {idx} (Hits: {hits}) ---")
        print(doc[:400].replace('\n', ' '))


if __name__ == "__main__":
    main()

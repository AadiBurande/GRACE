"""
Diagnostic: check pages and sample text of Item 1A chunks in DOC-NVDA-10-K-2025 and 2026.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.vector.chroma_client import chroma_client


def main():
    chroma_client.connect()
    collection = chroma_client.get_or_create_collection()

    for doc_id in ["DOC-NVDA-10-K-2025", "DOC-NVDA-10-K-2026"]:
        results = collection.get(
            where={
                "$and": [
                    {"document_id": {"$eq": doc_id}},
                    {"section": {"$eq": "Item 1A Risk Factors"}},
                ]
            },
            include=["documents", "metadatas"],
            limit=2000,
        )
        docs = results.get("documents", [])
        metas = results.get("metadatas", [])
        pages = sorted(list({m.get("page_start", 0) for m in metas}))
        print(f"\n{doc_id}: {len(docs)} chunks in Item 1A across pages {min(pages) if pages else 'N/A'} - {max(pages) if pages else 'N/A'}")
        print(f"Pages: {pages[:15]}...")

        # Look for supply chain / foundry / tsmc specifically
        tsmc_hits = []
        for doc, meta in zip(docs, metas):
            d_low = doc.lower()
            if "tsmc" in d_low or "taiwan semiconductor" in d_low or "single supplier" in d_low or "sole-source" in d_low or "foundry" in d_low:
                tsmc_hits.append((doc, meta))

        print(f"Found {len(tsmc_hits)} chunks mentioning TSMC/foundry/single supplier in Item 1A")
        for doc, meta in tsmc_hits[:2]:
            print(f"  Page {meta.get('page_start')}: {doc[:200].replace(chr(10), ' ')}...")


if __name__ == "__main__":
    main()

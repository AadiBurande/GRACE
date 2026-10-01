"""
Test retrieval with company/filing_type filtering and query reformulation.
"""
import sys
from pathlib import Path
import asyncio

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.llm.provider import get_llm_provider
from app.vector.chroma_client import chroma_client


async def main():
    llm = get_llm_provider()
    chroma_client.connect()
    col = chroma_client.get_or_create_collection()

    queries = [
        "What risk factors did NVIDIA disclose about supply chain concentration?",
        "What does NVIDIA's 10-K disclose about dependence on specific manufacturers and suppliers?",
        "NVIDIA supply chain concentration risk factors suppliers foundries manufacturing dependence",
    ]

    for q in queries:
        emb = (await llm.embed([q]))[0]
        where_filter = {
            "$and": [
                {"document_id": {"$in": ["DOC-NVDA-10-K-2025", "DOC-NVDA-10-K-2026"]}},
                {"filing_type": {"$eq": "10-K"}},
                {"section": {"$ne": "Preamble"}},
            ]
        }
        res = col.query(
            query_embeddings=[emb],
            n_results=6,
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )
        print(f"\n{'='*60}\nQuery: {q}\n{'='*60}")
        for i, (doc, meta, dist) in enumerate(zip(res["documents"][0], res["metadatas"][0], res["distances"][0]), 1):
            sim = 1.0 - dist
            sec = meta.get("section")
            page = meta.get("page_start")
            preview = doc[:120].replace('\n', ' ')
            print(f"[{i}] sim={sim:.4f} | {sec} | p.{page} | {preview}...")


if __name__ == "__main__":
    asyncio.run(main())

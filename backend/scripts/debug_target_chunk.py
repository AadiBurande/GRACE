"""
Diagnostic: check similarity of chunk 43 to various queries
"""
import sys
from pathlib import Path
import asyncio

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.llm.provider import get_llm_provider
from app.vector.chroma_client import chroma_client


async def main():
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
    ids = results.get("ids", [])

    target_idx = None
    for i, doc in enumerate(docs):
        if "limited number and geographic concentration of global suppliers" in doc:
            target_idx = i
            break

    print(f"Target chunk index: {target_idx}, ID: {ids[target_idx] if target_idx is not None else 'None'}")
    target_text = docs[target_idx]
    print(f"Target text:\n{target_text}\n")

    queries = [
        "What risk factors did NVIDIA disclose about supply chain concentration?",
        "What does NVIDIA's 10-K disclose about dependence on specific manufacturers and suppliers?",
        "supply chain concentration risks suppliers foundries contract manufacturers",
        "limited number and geographic concentration of global suppliers foundries",
    ]

    llm = get_llm_provider()
    for q in queries:
        emb = (await llm.embed([q]))[0]
        # Query ChromaDB with where={"document_id": {"$eq": "DOC-NVDA-10-K-2025"}}
        res = collection.query(
            query_embeddings=[emb],
            n_results=10,
            where={"document_id": {"$eq": "DOC-NVDA-10-K-2025"}},
            include=["documents", "distances"],
        )
        found_rank = None
        for rank, cid in enumerate(res["ids"][0], 1):
            if cid == ids[target_idx]:
                found_rank = rank
                dist = res["distances"][0][rank-1]
                break

        if found_rank:
            print(f"Query: '{q[:50]}...' -> Target FOUND at rank {found_rank} (sim={1.0-dist:.4f})")
        else:
            print(f"Query: '{q[:50]}...' -> Target NOT in top 10 (top 1: {res['ids'][0][0]}, sim={1.0-res['distances'][0][0]:.4f})")


if __name__ == "__main__":
    asyncio.run(main())

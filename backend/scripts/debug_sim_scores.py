"""
Diagnostic: what are the similarity scores of Item 1A chunks for the question?
"""
import sys
from pathlib import Path
import asyncio

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.llm.provider import get_llm_provider
from app.vector.chroma_client import chroma_client


async def main():
    question = "What risk factors did NVIDIA disclose about supply chain concentration?"
    print(f"Question: {question}\n")

    llm = get_llm_provider()
    embeddings = await llm.embed([question])
    query_emb = embeddings[0]

    chroma_client.connect()
    collection = chroma_client.get_or_create_collection()

    # Query without filter
    res_unfiltered = collection.query(
        query_embeddings=[query_emb],
        n_results=10,
        include=["documents", "metadatas", "distances"],
    )
    print("Top 10 UNFILTERED:")
    for i, (doc, meta, dist) in enumerate(zip(res_unfiltered["documents"][0], res_unfiltered["metadatas"][0], res_unfiltered["distances"][0]), 1):
        print(f"[{i}] sim={1.0-dist:.4f} | {meta.get('document_id')} | {meta.get('section')} | {doc[:100].replace(chr(10), ' ')}")

    # Query restricted to NVDA
    res_nvda = collection.query(
        query_embeddings=[query_emb],
        n_results=10,
        where={"document_id": {"$eq": "DOC-NVDA-10-K-2025"}},
        include=["documents", "metadatas", "distances"],
    )
    print("\nTop 10 NVDA 2025 ONLY:")
    for i, (doc, meta, dist) in enumerate(zip(res_nvda["documents"][0], res_nvda["metadatas"][0], res_nvda["distances"][0]), 1):
        print(f"[{i}] sim={1.0-dist:.4f} | {meta.get('document_id')} | {meta.get('section')} | {doc[:100].replace(chr(10), ' ')}")

    # Query restricted to NVDA Item 1A
    res_item1a = collection.query(
        query_embeddings=[query_emb],
        n_results=5,
        where={
            "$and": [
                {"document_id": {"$eq": "DOC-NVDA-10-K-2025"}},
                {"section": {"$eq": "Item 1A Risk Factors"}},
            ]
        },
        include=["documents", "metadatas", "distances"],
    )
    print("\nTop 5 NVDA 2025 ITEM 1A ONLY:")
    for i, (doc, meta, dist) in enumerate(zip(res_item1a["documents"][0], res_item1a["metadatas"][0], res_item1a["distances"][0]), 1):
        print(f"[{i}] sim={1.0-dist:.4f} | {meta.get('document_id')} | {meta.get('section')} | {doc[:100].replace(chr(10), ' ')}")


if __name__ == "__main__":
    asyncio.run(main())

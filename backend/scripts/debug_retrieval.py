"""
Diagnostic script: test vector search queries and see which chunks & sections are returned.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.llm.provider import get_llm_provider
from app.vector.chroma_client import chroma_client


async def test_query(query: str, section_filter: str = None):
    print(f"\n{'='*60}\nTesting query: '{query}' (filter={section_filter})\n{'='*60}")
    llm = get_llm_provider()
    embeddings = await llm.embed([query])
    query_emb = embeddings[0]

    chroma_client.connect()
    collection = chroma_client.get_or_create_collection()

    kwargs = {
        "query_embeddings": [query_emb],
        "n_results": 10,
        "include": ["documents", "metadatas", "distances"],
    }
    if section_filter:
        kwargs["where"] = {"section": {"$eq": section_filter}}

    results = collection.query(**kwargs)
    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    dists = results.get("distances", [[]])[0]

    for i, (doc, meta, dist) in enumerate(zip(docs, metas, dists), 1):
        sim = 1.0 - dist
        sec = meta.get("section", "?")
        doc_id = meta.get("document_id", "?")
        page = meta.get("page_start", "?")
        print(f"[{i}] sim={sim:.3f} | {doc_id} | {sec} | page {page}")
        preview = doc[:150].replace('\n', ' ')
        print(f"    {preview}...")


async def main():
    await test_query("What risk factors did NVIDIA disclose about supply chain concentration?")
    await test_query("What does NVIDIA's 10-K disclose about dependence on specific manufacturers and suppliers?")
    await test_query("What does NVIDIA disclose about supply chain risks, manufacturing concentration, or single-source suppliers?")
    await test_query("supply chain concentration single-source manufacturing suppliers TSMC risk factors")


if __name__ == "__main__":
    asyncio.run(main())

"""
Test enhanced vector search pipeline with entity filtering and query cleanup.
"""
import sys
import re
from pathlib import Path
import asyncio

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.llm.provider import get_llm_provider
from app.vector.chroma_client import chroma_client
from app.agents.confidence import score_confidence
from app.models.retrieval import SubQuestion, ToolResult, ToolName

COMPANY_MAP = {
    "nvidia": "NVDA",
    "nvda": "NVDA",
    "amd": "AMD",
    "advanced micro devices": "AMD",
    "intel": "INTC",
    "intc": "INTC",
    "qualcomm": "QCOM",
    "qcom": "QCOM",
    "broadcom": "AVGO",
    "avgo": "AVGO",
    "micron": "MU",
    "mu": "MU",
    "applied materials": "AMAT",
    "amat": "AMAT",
    "lam research": "LRCX",
    "lrcx": "LRCX",
    "kla": "KLAC",
    "klac": "KLAC",
    "texas instruments": "TXN",
    "txn": "TXN",
}


def build_semantic_query(question: str) -> str:
    """Strip conversational filler and extract core semantic search query."""
    q = question
    # Remove common conversational prefixes
    filler_patterns = [
        r"^what\s+(does|did|is|are)\s+[\w\s']+\s+(disclose|state|say|report|note)\s+about\s+",
        r"^what\s+(are\s+the\s+)?risk\s+factors\s+(did|does)\s+[\w\s']+\s+(disclose|state|report)\s+about\s+",
        r"^what\s+are\s+[\w\s']+\s+disclosures\s+regarding\s+",
        r"^what\s+are\s+the\s+",
        r"^how\s+does\s+[\w\s']+\s+",
    ]
    cleaned = q
    for pat in filler_patterns:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE)
    
    # If question is about risk factors, ensure risk keywords are included
    if "risk" in q.lower() or "supplier" in q.lower() or "supply chain" in q.lower():
        return f"{cleaned.strip()} supply chain suppliers foundries manufacturers concentration risk factors"
    return cleaned.strip()


async def main():
    llm = get_llm_provider()
    chroma_client.connect()
    col = chroma_client.get_or_create_collection()

    sub_q_text = "What risk factors did NVIDIA disclose about supply chain concentration?"
    print(f"Original sub-question: {sub_q_text}")

    # 1. Detect company & filing
    ticker = None
    for name, sym in COMPANY_MAP.items():
        if re.search(rf"\b{name}\b", sub_q_text, re.IGNORECASE):
            ticker = sym
            break

    print(f"Detected ticker: {ticker}")

    # 2. Build where filter
    where_conditions = []
    if ticker:
        # Find matching doc IDs in collection
        matched_docs = [f"DOC-{ticker}-10-K-2025", f"DOC-{ticker}-10-K-2026"]
        where_conditions.append({"document_id": {"$in": matched_docs}})
    where_conditions.append({"section": {"$ne": "Preamble"}})

    where_filter = {"$and": where_conditions} if len(where_conditions) > 1 else where_conditions[0]

    # 3. Formulate query
    dense_query = build_semantic_query(sub_q_text)
    print(f"Dense query: {dense_query}")

    # 4. Search
    emb = (await llm.embed([dense_query]))[0]
    res = col.query(
        query_embeddings=[emb],
        n_results=6,
        where=where_filter,
        include=["documents", "metadatas", "distances"],
    )

    docs = res["documents"][0]
    metas = res["metadatas"][0]
    dists = res["distances"][0]

    content_lines = [f"Found {len(docs)} relevant chunk(s):\n"]
    for i, (doc, meta, dist) in enumerate(zip(docs, metas, dists), 1):
        sim = 1.0 - dist
        sec = meta.get("section")
        p = meta.get("page_start")
        doc_id = meta.get("document_id")
        content_lines.append(f"  [{i}] (similarity={sim:.2f}) {doc_id} | {sec} | page {p}")
        content_lines.append(f"      {doc[:800]}")
        content_lines.append("")

    full_content = "\n".join(content_lines)
    print("\nRETRIEVED CONTENT PREVIEW:")
    print(full_content[:1500])

    # 5. Score confidence with LLM
    sq = SubQuestion(
        id="SQ-test",
        order=1,
        question=sub_q_text,
        preferred_tool=ToolName.VECTOR_SEARCH,
        dependencies=[],
    )
    tr = ToolResult(
        tool_name=ToolName.VECTOR_SEARCH,
        content=full_content,
        source_refs=[],
        raw_confidence=1.0 - dists[0],
        latency_ms=100.0,
    )

    print("\nScoring confidence with LLM...")
    conf = await score_confidence(sq, tr)
    print(f"\nCONFIDENCE RESULT:")
    print(f"Score: {conf.score}")
    print(f"Justification: {conf.justification}")
    print(f"Suggested tool: {conf.suggested_tool}")


if __name__ == "__main__":
    asyncio.run(main())

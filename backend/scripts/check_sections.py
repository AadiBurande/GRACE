"""
Diagnostic: show what sections are indexed in ChromaDB.
Run from backend/: poetry run python scripts/check_sections.py
"""
import sys
from collections import Counter
from pathlib import Path

# Ensure app is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.vector.chroma_client import chroma_client


def main() -> None:
    chroma_client.connect()
    collection = chroma_client.get_or_create_collection()
    total = collection.count()
    print(f"Total chunks in ChromaDB: {total}\n")

    for doc_id in ["DOC-NVDA-10-K-2025", "DOC-NVDA-10-K-2026"]:
        results = collection.get(
            where={"document_id": {"$eq": doc_id}},
            include=["metadatas"],
            limit=2000,
        )
        metas = results.get("metadatas") or []
        if not metas:
            print(f"{doc_id}: no chunks found")
            continue

        sections = Counter(m.get("section", "?") for m in metas)
        print(f"{doc_id} — {len(metas)} chunks:")
        for sec, cnt in sections.most_common():
            risk_flag = " [RISK FACTOR SECTION]" if "risk" in sec.lower() or "1a" in sec.lower() else ""
            print(f"  {cnt:3d}  {sec}{risk_flag}")
        print()


if __name__ == "__main__":
    main()

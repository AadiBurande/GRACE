import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from app.vector.chroma_client import chroma_client

chroma_client.connect()
col = chroma_client.get_or_create_collection()
matched_docs = ["DOC-NVDA-10-K-2025", "DOC-NVDA-10-K-2026"]
res = col.get(where={"document_id": {"$in": matched_docs}}, limit=5)
print("Matched chunks with $in:", len(res["ids"]))

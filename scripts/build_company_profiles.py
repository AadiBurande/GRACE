"""
One short "what this company does" profile per company, for resolving questions
that say "the company" without naming it (app/tools/company_resolver.py).

For each company: the passages of its latest 10-K that best match a
business-overview query (vector search restricted to that filing, boilerplate
dropped) are summarised by the local model into two sentences, using only
those passages. Parsing "Item 1. Business" directly is unreliable across these
filings (tables of contents, forward-looking boilerplate), and the raw top
passage is often boilerplate too.

Writes data/metadata/company_profiles.json: {ticker: {name, document_id, profile}}.
Usage (from backend/):
    poetry run python ../scripts/build_company_profiles.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402
from app.llm.provider import get_embedder, get_llm_provider  # noqa: E402
from app.tools.vector_search_tool import _parent_texts, expand_to_sentences  # noqa: E402
from app.vector.chroma_client import chroma_client  # noqa: E402

MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
OUT = ROOT / "data" / "metadata" / "company_profiles.json"
PROFILE_CHARS = 600
_BOILERPLATE = ("forward-looking", "table of contents", "cautioned", "notes to consolidated",
                "independent registered public accounting", "item 7", "form 10-k summary")


async def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    latest: dict[str, dict] = {}
    for rec in manifest:
        if rec["filing_type"] == "10-K" and rec["filing_date"] > latest.get(rec["ticker"], {}).get("filing_date", ""):
            latest[rec["ticker"]] = rec

    chroma_client.connect()
    collection = chroma_client.get_or_create_collection()
    llm = get_llm_provider()
    # --tickers A B: build only these companies and keep the others' stored profiles (new filings)
    only = {t.upper() for t in sys.argv[sys.argv.index("--tickers") + 1:]} if "--tickers" in sys.argv else set()
    profiles = json.loads(OUT.read_text(encoding="utf-8")) if only and OUT.exists() else {}
    for ticker, rec in sorted(latest.items()):
        if only and ticker not in only:
            continue
        query = (f"{settings.embed_query_prefix}{rec['company']} business overview: what the company does, "
                 f"its products, platforms and the markets it serves")
        embedding = (await get_embedder().embed([query]))[0]
        hits = collection.query(query_embeddings=[embedding], n_results=12,
                                where={"document_id": rec["document_id"]},
                                include=["documents", "metadatas"])
        parents = _parent_texts(rec["document_id"])
        passages = []
        for doc, meta in zip(hits["documents"][0], hits["metadatas"][0]):
            parent = parents.get(meta.get("parent_chunk_id", ""), "")
            text = expand_to_sentences(doc, parent) if parent else doc
            if not any(b in text.lower() for b in _BOILERPLATE):
                passages.append(text)
        excerpt = "\n\n".join(passages[:5])[:3000]
        profile = (await llm.generate(
            prompt=(f"Excerpts from {rec['company']}'s annual report:\n\n{excerpt}\n\n"
                    f"In two sentences, using only these excerpts, say what {rec['company']} does: "
                    f"its main products or platforms and the markets it serves."),
            temperature=0.0, max_tokens=120,
        )).strip()[:PROFILE_CHARS]
        profiles[ticker] = {"name": rec["company"], "document_id": rec["document_id"], "profile": profile}
        print(f"{ticker}: {profile[:140]}…", flush=True)

    profiles = dict(sorted(profiles.items()))
    OUT.write_text(json.dumps(profiles, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    asyncio.run(main())

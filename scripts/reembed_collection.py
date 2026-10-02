"""
Re-embed the vector index with nomic-embed-text's task prefixes.

nomic-embed-text is trained with "search_document: " / "search_query: "
prefixes; the original index (collection `graphrag_chunks`) was embedded
without them, and similarities came out nearly flat (0.64-0.70 for relevant
and irrelevant chunks alike). This copies every chunk — same ids, text and
metadata — into a new collection (default: settings.chroma_collection_name,
`graphrag_chunks_v2`) embedded as "search_document: <text>". The old
collection is left untouched for comparison or rollback.

Any embedding model: --model and --document-prefix build an index for a
different embedding model (Phase 2 retrieval comparison). The target
collection records the model and prefix in its metadata, so an index can't be
queried with the wrong embedding model unnoticed.

Resumable: ids already in the target are skipped. Usage (from backend/):
    poetry run python ../scripts/reembed_collection.py
    poetry run python ../scripts/reembed_collection.py --source graphrag_chunks --target graphrag_chunks_v2
    poetry run python ../scripts/reembed_collection.py --source graphrag_chunks_v2 \
        --target graphrag_chunks_qwen3emb --model qwen3-embedding:0.6b --document-prefix ""
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402
from app.llm.ollama_provider import OllamaProvider  # noqa: E402
from app.utils.logging import setup_logging  # noqa: E402
from app.vector.chroma_client import chroma_client  # noqa: E402

PAGE = 256


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="graphrag_chunks")
    parser.add_argument("--target", default=settings.chroma_collection_name)
    parser.add_argument("--model", default=settings.embed_model, help="Ollama embedding model")
    parser.add_argument("--document-prefix", default=settings.embed_document_prefix,
                        help='Prefix for each chunk ("" for models without task prefixes)')
    args = parser.parse_args()
    if args.source == args.target:
        sys.exit("source and target must differ")
    setup_logging()

    chroma_client.connect()
    source = chroma_client.get_or_create_collection(name=args.source)
    target = chroma_client.get_or_create_collection(
        name=args.target,
        metadata={"hnsw:space": "cosine", "embed_model": args.model, "document_prefix": args.document_prefix},
    )
    total = source.count()
    done = set(target.get(include=[])["ids"]) if target.count() else set()
    print(f"{args.source}: {total} chunks; {args.target}: {len(done)} already embedded", flush=True)

    llm = OllamaProvider(embed_model=args.model)
    prefix = args.document_prefix
    started, added = time.time(), 0
    for offset in range(0, total, PAGE):
        page = source.get(limit=PAGE, offset=offset, include=["documents", "metadatas"])
        rows = [
            (i, d, m) for i, d, m in zip(page["ids"], page["documents"], page["metadatas"])
            if i not in done and d
        ]
        if not rows:
            continue
        vectors = await llm.embed([prefix + d for _, d, _ in rows])
        target.add(
            ids=[i for i, _, _ in rows],
            documents=[d for _, d, _ in rows],
            metadatas=[m for _, _, m in rows],
            embeddings=vectors,
        )
        added += len(rows)
        rate = added / max(time.time() - started, 1e-6)
        left = (total - len(done) - added) / max(rate, 1e-6)
        print(f"  {min(offset + PAGE, total)}/{total}  +{added} embedded  {rate:.1f}/s  ~{left / 60:.0f} min left",
              flush=True)

    print(f"Done: {args.target} holds {target.count()} of {total} chunks", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

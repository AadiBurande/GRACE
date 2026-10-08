"""
Company attributes with provenance — the data behind identifying a company that
a question describes without naming it (app/tools/company_resolver.py).

For each company, from its latest 10-K:
  hq        the cover page's "Address of principal executive offices": city,
            state and ZIP, with the verbatim quote and the chunk it came from
  industry  a short industry label, the main products and the markets served,
            extracted by the local model from the business-overview passages
            only; a product or market term is kept only if it appears in those
            passages, the label only if its words do
  profile   the one-line profile (data/metadata/company_profiles.json) and its source

Writes data/metadata/company_attributes.json; --write-graph also sets them on
the canonical Company nodes (hq_city, hq_state, …, each with its
source_document_id), so the graph holds them with provenance.

Usage (from backend/):
    poetry run python ../scripts/build_company_attributes.py
    poetry run python ../scripts/build_company_attributes.py --write-graph
    poetry run python ../scripts/build_company_attributes.py --write-graph --tickers ADI ON      # new companies only
    poetry run python ../scripts/build_company_attributes.py --write-graph --hq-only             # headquarters only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402

MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
PROFILES = ROOT / "data" / "metadata" / "company_profiles.json"
OUT = ROOT / "data" / "metadata" / "company_attributes.json"
CHUNKS = ROOT / "backend" / "data" / "chunks"

US_STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
    "Connecticut": "CT", "Delaware": "DE", "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID",
    "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
    "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY", "North Carolina": "NC",
    "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR", "Pennsylvania": "PA",
    "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX",
    "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA", "West Virginia": "WV",
    "Wisconsin": "WI", "Wyoming": "WY", "District of Columbia": "DC",
}
_STATE_NAMES = {abbr: name for name, abbr in US_STATES.items()}
# "(Address of principal executive offices)" and "(Address, zip code and telephone number, including
# area code, of principal executive offices)"
_MARKER = re.compile(r"address\b[^()]{0,90}?\bprincipal\s+executive\s+offices", re.IGNORECASE)
# State names in any case ("MASSACHUSETTS"); two-letter codes only in upper case ("in" is not Indiana)
_STATE_ALT = ("(?i:" + "|".join(sorted((re.escape(s) for s in US_STATES), key=len, reverse=True)) + ")|"
              + "|".join(sorted(US_STATES.values())))
_CITY = r"(?P<city>[A-Z][A-Za-z.'-]*(?:\s+[A-Z][A-Za-z.'-]*){0,4})"
_ZIP = r"(?<![\d-])(?P<zip>\d{5})(?:\s*-\s*\d{4})?(?!\d)"
# "Santa Clara, California 95054" — the usual layout
_CITY_STATE_ZIP = re.compile(rf"{_CITY}\s*,\s*(?P<state>{_STATE_ALT})\s+{_ZIP}")
# "675 Almanor Avenue 94085 Sunnyvale, California (Address …) (Zip Code)" — the ZIP cell flattened before the city
_ZIP_CITY_STATE = re.compile(rf"{_ZIP}\s+{_CITY}\s*,\s*(?P<state>{_STATE_ALT})(?![A-Za-z])")
# Street words: the city follows the last of them ("2485 Augustine Drive Santa Clara")
_STREET = {"drive", "dr", "avenue", "ave", "boulevard", "blvd", "parkway", "pkwy", "expressway", "way", "street",
           "st", "road", "rd", "box", "suite", "plaza", "lane", "court", "circle", "highway", "center"}
_STOP = {"and", "the", "for", "with", "that", "from", "into", "their", "its", "of", "in", "a", "an"}
_STATE_BY_UPPER = {**{name.upper(): name for name in US_STATES}, **_STATE_NAMES}   # "MASSACHUSETTS" / "MA" → name


def parse_hq(text: str) -> Optional[Dict[str, str]]:
    """City, state and ZIP of the principal executive offices on a 10-K cover page."""
    text = re.sub(r"\s+", " ", text)
    m = _MARKER.search(text)
    if not m:
        return None
    window = text[max(0, m.start() - 400): m.start()]
    found = list(_CITY_STATE_ZIP.finditer(window)) or list(_ZIP_CITY_STATE.finditer(window))
    if not found:
        return None
    hit = found[-1]
    words = hit.group("city").split()
    cut = max((i + 1 for i, w in enumerate(words) if w.lower().rstrip(".") in _STREET), default=0)
    city = " ".join(words[cut:])
    if city.isupper():                      # "NORTH READING" on an all-capitals cover page
        city = city.title()
    state = hit.group("state")
    quote = window[max(0, hit.start() - 70): hit.end()].strip()
    return {"city": city, "state": _STATE_BY_UPPER.get(state.upper(), state), "zip": hit.group("zip"),
            "quote": quote + " (Address of principal executive offices)"}


def _content_words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z][a-z-]{3,}", text.lower()) if w not in _STOP]


def supported_terms(terms: List[str], passages: str) -> List[str]:
    """Terms that appear in the passages (case-insensitive), first occurrence order, no duplicates."""
    low, seen, kept = passages.lower(), set(), []
    for t in terms:
        t = t.strip()
        if t and t.lower() in low and t.lower() not in seen:
            seen.add(t.lower())
            kept.append(t)
    return kept


def label_supported(label: str, passages: str) -> bool:
    words = _content_words(label)
    low = passages.lower()
    return bool(words) and sum(w in low for w in words) / len(words) >= 0.5


def supporting_sentence(label: str, passages: str) -> str:
    """The passage sentence sharing most content words with the label (its quote)."""
    words = set(_content_words(label))
    sentences = re.split(r"(?<=[.!?])\s+", passages)
    best = max(sentences, key=lambda s: len(words & set(_content_words(s))), default="")
    return best.strip()[:400]


class _Business(BaseModel):
    industry: str = Field(..., description="3-8 words naming the company's industry, in the excerpts' words")
    products: List[str] = Field(default_factory=list, description="Main products or platforms, as written")
    markets: List[str] = Field(default_factory=list, description="Markets or customer groups served, as written")


def _latest_10k() -> Dict[str, dict]:
    latest: Dict[str, dict] = {}
    for rec in json.loads(MANIFEST.read_text(encoding="utf-8")):
        if rec["filing_type"] == "10-K" and rec["filing_date"] > latest.get(rec["ticker"], {}).get("filing_date", ""):
            latest[rec["ticker"]] = rec
    return latest


def _cover_page(document_id: str) -> Optional[Dict[str, str]]:
    data = json.loads((CHUNKS / document_id / "chunks.json").read_text(encoding="utf-8"))
    chunks = data.get("chunks", data) if isinstance(data, dict) else data
    for chunk in chunks[:60]:
        hq = parse_hq(chunk.get("text", ""))
        if hq:
            return {**hq, "source_document_id": document_id, "source_chunk_id": chunk.get("chunk_id", "")}
    return None


async def _business(rec: dict) -> Dict[str, object]:
    from app.llm.provider import get_embedder, get_llm_provider
    from app.tools.vector_search_tool import _parent_texts, expand_to_sentences
    from app.vector.chroma_client import chroma_client

    query = (f"{settings.embed_query_prefix}{rec['company']} business overview: what the company does, "
             f"its products, platforms and the markets it serves")
    embedding = (await get_embedder().embed([query]))[0]
    hits = chroma_client.get_or_create_collection().query(
        query_embeddings=[embedding], n_results=12, where={"document_id": rec["document_id"]},
        include=["documents", "metadatas"])
    parents = _parent_texts(rec["document_id"])
    passages, chunk_ids = [], []
    for doc, meta, cid in zip(hits["documents"][0], hits["metadatas"][0], hits["ids"][0]):
        parent = parents.get(meta.get("parent_chunk_id", ""), "")
        text = expand_to_sentences(doc, parent) if parent else doc
        if "forward-looking" not in text.lower() and "table of contents" not in text.lower():
            passages.append(text)
            chunk_ids.append(cid)
    excerpt = "\n\n".join(passages[:5])[:3500]
    prompt = (f"Excerpts from {rec['company']}'s annual report:\n\n{excerpt}\n\n"
              f"Using ONLY these excerpts, give {rec['company']}'s industry (3-8 words), its main products or "
              f"platforms, and the markets it serves. Copy terms exactly as the excerpts write them.")
    try:
        biz = await get_llm_provider().generate_structured(
            prompt=prompt, output_model=_Business, temperature=0.0, max_tokens=300)
    except ValueError:
        # Seen with one filing: the model copies the JSON schema back instead of filling it, at any
        # sampling setting. Showing the shape of the answer, as the leadership prompts do, gets it filled.
        shaped = (prompt + '\n\nReturn JSON: {"industry": "<3-8 words>", "products": ["<product or platform>"], '
                           '"markets": ["<market or customer group>"]}')
        try:
            biz = await get_llm_provider().generate_structured(
                prompt=shaped, output_model=_Business, temperature=0.0, max_tokens=300)
        except ValueError as e:
            # No usable output: leave the business attributes empty (the coverage report flags it)
            print(f"{rec['ticker']}: business attributes not extracted ({str(e)[:80]})", flush=True)
            biz = _Business(industry="")
    out: Dict[str, object] = {
        "products": supported_terms(biz.products, excerpt)[:12],
        "markets": supported_terms(biz.markets, excerpt)[:8],
        "source_document_id": rec["document_id"],
        "source_chunk_ids": chunk_ids[:5],
    }
    if label_supported(biz.industry, excerpt):
        out["industry"] = biz.industry.strip()
        out["industry_quote"] = supporting_sentence(biz.industry, excerpt)
    return out


async def write_graph(attributes: Dict[str, dict]) -> None:
    from app.graph.neo4j_client import neo4j_client

    await neo4j_client.connect()
    try:
        for ticker, a in attributes.items():
            hq, biz, prof = a.get("hq") or {}, a.get("business") or {}, a.get("profile") or {}
            await neo4j_client.execute_write(
                "MATCH (c:Company {ticker: $ticker}) "
                "SET c.hq_city = $city, c.hq_state = $state, c.hq_zip = $zip, c.hq_quote = $hq_quote, "
                "c.hq_source_document_id = $hq_doc, c.hq_source_chunk_id = $hq_chunk, "
                "c.industry = $industry, c.industry_quote = $industry_quote, c.products = $products, "
                "c.markets = $markets, c.industry_source_document_id = $biz_doc, "
                "c.profile = $profile, c.profile_source_document_id = $profile_doc",
                {"ticker": ticker, "city": hq.get("city"), "state": hq.get("state"), "zip": hq.get("zip"),
                 "hq_quote": hq.get("quote"), "hq_doc": hq.get("source_document_id"),
                 "hq_chunk": hq.get("source_chunk_id"), "industry": biz.get("industry"),
                 "industry_quote": biz.get("industry_quote"), "products": biz.get("products") or [],
                 "markets": biz.get("markets") or [], "biz_doc": biz.get("source_document_id"),
                 "profile": prof.get("profile"), "profile_doc": prof.get("document_id")})
            print(f"graph: {ticker} attributes set", flush=True)
    finally:
        await neo4j_client.close()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write-graph", action="store_true", help="Also set the attributes on the Company nodes")
    parser.add_argument("--graph-only", action="store_true", help="Write the existing JSON to the graph")
    parser.add_argument("--tickers", nargs="*",
                        help="Build only these companies and keep the others' stored attributes (new filings)")
    parser.add_argument("--hq-only", action="store_true",
                        help="Re-read only the headquarters from the cover page (no model call); "
                             "the stored business attributes are kept")
    args = parser.parse_args()
    if args.graph_only:
        await write_graph(json.loads(OUT.read_text(encoding="utf-8")))
        return

    from app.vector.chroma_client import chroma_client

    chroma_client.connect()
    profiles = json.loads(PROFILES.read_text(encoding="utf-8")) if PROFILES.exists() else {}
    only = {t.upper() for t in args.tickers or []}
    keep_stored = (only or args.hq_only) and OUT.exists()
    attributes: Dict[str, dict] = json.loads(OUT.read_text(encoding="utf-8")) if keep_stored else {}
    for ticker, rec in sorted(_latest_10k().items()):
        if only and ticker not in only:
            continue
        if args.hq_only and ticker in attributes:
            attributes[ticker]["hq"] = _cover_page(rec["document_id"])
            hq = attributes[ticker]["hq"] or {}
            print(f"{ticker}: HQ {hq.get('city')}, {hq.get('state')} {hq.get('zip')}", flush=True)
            continue
        attributes[ticker] = {
            "name": rec["company"],
            "hq": _cover_page(rec["document_id"]),
            "business": await _business(rec),
            "profile": profiles.get(ticker),
        }
        hq, biz = attributes[ticker]["hq"] or {}, attributes[ticker]["business"]
        print(f"{ticker}: HQ {hq.get('city')}, {hq.get('state')} | industry: {biz.get('industry')} | "
              f"products: {', '.join(biz.get('products', [])[:5])}", flush=True)
    attributes = dict(sorted(attributes.items()))
    OUT.write_text(json.dumps(attributes, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {OUT}")
    if args.write_graph:
        await write_graph({t: a for t, a in attributes.items() if not only or t in only})


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())

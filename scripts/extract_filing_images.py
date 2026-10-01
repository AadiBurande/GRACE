"""
Chart extraction for HTML filings — the multimodal input for the vision tool.

The corpus is EDGAR HTML, so there are no PDF pages to run a layout model on.
Instead, the charts are the image files each filing's HTML references (the
10-K stock-performance graph, proxy pay-versus-performance charts, …), stored
in the same EDGAR accession folder. For every <img> in a filing this script:

  1. keeps it only if the text around it looks like a chart ("cumulative total
     return", "performance graph", "pay versus performance", …) — proxies
     reference hundreds of icons, photos and signatures;
  2. downloads it from EDGAR (SEC User-Agent, rate-limited), skips images too
     small to be charts, and saves it as backend/data/images/<doc>/<asset_id>.png;
  3. writes a sidecar <asset_id>.json: caption (alt text + surrounding text),
     section, estimated page, company, filing — the metadata the vision tool
     uses to pick the right chart and the evidence drawer shows.

Resumable (existing assets are skipped). Usage (from backend/):
    poetry run python ../scripts/extract_filing_images.py
    poetry run python ../scripts/extract_filing_images.py --docs DOC-NVDA-10-K-2026
    poetry run python ../scripts/extract_filing_images.py --recaption   # rewrite captions only
"""

from __future__ import annotations

import argparse
import html as htmllib
import io
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
from PIL import Image  # noqa: E402

from app.config.settings import settings  # noqa: E402

MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
PROCESSED = ROOT / "backend" / "data" / "processed"
IMAGES = ROOT / "backend" / "data" / "images"
RATE_DELAY_S = 0.15          # SEC fair-access: ≤ 10 requests/second
MIN_WIDTH, MIN_HEIGHT, MIN_BYTES = 300, 150, 6_000

CHART_CUES = re.compile(
    r"cumulative total|total (?:share|stock)holder return|performance graph|stock performance|"
    r"comparison of (?:five|5)|pay versus performance|compensation actually paid|"
    r"\bgraph\b|\bchart\b|revenue by|net revenue|\bTSR\b",
    re.IGNORECASE,
)
_IMG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_SRC = re.compile(r'src\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_ALT = re.compile(r'alt\s*=\s*["\']([^"\']*)["\']', re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_ITEM = re.compile(r"\bItem\s+\d+[A-C]?\.?\s+[A-Z][A-Za-z ,'’&-]{3,60}")


def _text(fragment: str) -> str:
    # A byte-window slice can start or end inside a tag: drop the partial tag too
    fragment = re.sub(r"^[^<]*?>", " ", fragment)   # tail of a tag cut at the start
    fragment = re.sub(r"<[^>]*$", " ", fragment)    # head of a tag cut at the end
    return re.sub(r"\s+", " ", htmllib.unescape(_TAG.sub(" ", fragment))).strip()


def _trim_words(text: str, head: bool) -> str:
    """Cut a character window back to whole words (head=True drops a partial first word)."""
    if head and " " in text:
        return text.split(" ", 1)[1]
    if not head and " " in text:
        return text.rsplit(" ", 1)[0]
    return text


def _asset_type(context: str) -> str:
    c = context.lower()
    # Proxy pay-vs-performance charts also mention TSR, so the pay cues win
    if "pay versus performance" in c or "compensation actually paid" in c:
        return "pay_vs_performance_chart"
    if "cumulative total" in c or "stockholder return" in c or "shareholder return" in c or "performance graph" in c:
        return "stock_performance_chart"
    return "chart"


def candidates(record: dict) -> list[dict]:
    """Chart-like images a filing references, with caption and position."""
    raw = Path(record["local_path"]).read_text(encoding="utf-8", errors="replace")
    total_pages = 0
    meta_path = PROCESSED / record["document_id"] / "metadata.json"
    if meta_path.exists():
        total_pages = json.loads(meta_path.read_text(encoding="utf-8")).get("total_pages") or 0
    found, seen = [], set()
    for m in _IMG.finditer(raw):
        src = _SRC.search(m.group(0))
        if not src or src.group(1).startswith("data:") or src.group(1) in seen:
            continue
        seen.add(src.group(1))
        alt = (_ALT.search(m.group(0)) or [None, ""])[1]
        if not re.search(r"[A-Za-z]{3}", alt):
            alt = ""  # EDGAR alt text is often just an id number
        long_before = _text(raw[max(0, m.start() - 8000):m.start()])[-1500:]
        before = long_before[-500:]
        after = _text(raw[m.end():m.end() + 3000])[:300]
        context = f"{alt} {before} {after}"
        if not CHART_CUES.search(context):
            continue
        items = _ITEM.findall(_text(raw[max(0, m.start() - 60000):m.start()]))
        found.append({
            "src": src.group(1),
            "alt": alt.strip(),
            "caption": f"{alt + ' — ' if alt else ''}{_trim_words(before[-250:], True)} {_trim_words(after[:150], False)}"[:500].strip(),
            "section": items[-1].strip() if items else "",
            "page_number": int(m.start() / max(len(raw), 1) * total_pages) + 1 if total_pages else 0,
            "asset_type": _asset_type(f"{alt} {long_before} {after}"),
        })
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--docs", nargs="*")
    parser.add_argument("--out", type=Path, default=IMAGES,
                        help="Output folder (default: backend/data/images, where the vision tool reads)")
    parser.add_argument("--recaption", action="store_true",
                        help="Only refresh caption/section/type of existing sidecars from the local HTML (no downloads)")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    headers = {"User-Agent": settings.sec_user_agent}
    kept_total = 0
    with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as client:
        for rec in sorted(manifest, key=lambda r: r["document_id"]):
            doc = rec["document_id"]
            if args.docs and doc not in args.docs:
                continue
            accession_dir = Path(rec["local_path"]).parent.name
            out_dir = args.out / doc
            kept = 0
            cands = candidates(rec)
            for cand in cands:
                stem = re.sub(r"[^A-Za-z0-9_-]", "_", Path(cand["src"]).stem)
                asset_id = f"IMG-{rec['ticker']}-{stem}"
                png, sidecar = out_dir / f"{asset_id}.png", out_dir / f"{asset_id}.json"
                if png.exists() and sidecar.exists():
                    if args.recaption:
                        meta = json.loads(sidecar.read_text(encoding="utf-8"))
                        meta.update(caption=cand["caption"], alt_text=cand["alt"], section=cand["section"],
                                    asset_type=cand["asset_type"])
                        sidecar.write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
                    kept += 1
                    continue
                if args.recaption:
                    continue
                url = f"https://www.sec.gov/Archives/edgar/data/{rec['cik']}/{accession_dir}/{cand['src']}"
                time.sleep(RATE_DELAY_S)
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    img = Image.open(io.BytesIO(resp.content))
                    img.load()
                except Exception as e:
                    print(f"   ! {doc} {cand['src']}: {e}", flush=True)
                    continue
                if img.width < MIN_WIDTH or img.height < MIN_HEIGHT or len(resp.content) < MIN_BYTES:
                    continue  # icon, signature or logo — not a chart
                out_dir.mkdir(parents=True, exist_ok=True)
                img.convert("RGB").save(png, "PNG")
                sidecar.write_text(json.dumps({
                    "asset_id": asset_id,
                    "document_id": doc,
                    "company": rec["company"],
                    "ticker": rec["ticker"],
                    "filing_type": rec["filing_type"],
                    "filing_date": rec["filing_date"],
                    "asset_type": cand["asset_type"],
                    "caption": cand["caption"],
                    "alt_text": cand["alt"],
                    "section": cand["section"],
                    "page_number": cand["page_number"],
                    "source_url": url,
                    "width": img.width,
                    "height": img.height,
                    # Relative to the images folder, so the folder can be moved
                    "image_path": f"{doc}/{asset_id}.png",
                }, indent=1, ensure_ascii=False), encoding="utf-8")
                kept += 1
            kept_total += kept
            print(f"{doc}: {len(cands)} chart-like images referenced, {kept} kept", flush=True)
    print(f"\nDone: {kept_total} chart assets in {args.out}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()

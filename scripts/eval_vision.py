"""
Phase 2 vision comparison: read charts with each vision model and score the
readings against the exact values the filings print in their own tables.

The charts are deliberately outside the frozen held-out set v3 (backend/eval/
heldout_v3.jsonl cites the 2026 10-K graphs and the 2026 proxies' pay-versus-
performance charts): the previous year's charts of the same kind are used, so
choosing a vision model never looks at a held-out answer.

Kinds:
  stock  every legend series' last value (incl. near-overlapping lines)
  pvp    pay-versus-performance: CEO compensation actually paid (CAP) and both
         TSR values for the latest year (dense bar + line charts)

Usage (from backend/):
    poetry run python ../scripts/eval_vision.py --models qwen2.5vl:3b qwen3.5:4b qwen3.5:9b
Writes backend/eval/results/<stamp>_vision/{readings.json, side_by_side.md}. Each model starts with no
model loaded (comparable VRAM peaks).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402
from app.evaluation.resources import ResourceMonitor  # noqa: E402
from app.llm import stats as llm_stats  # noqa: E402
from app.llm.ollama_provider import OllamaProvider  # noqa: E402
from app.llm.provider import parse_json_object  # noqa: E402
from app.tools.vision_analysis_tool import _encode_image  # noqa: E402

# (label, aliases matched against the model's series name, true last value)
ITEMS = [
    {"asset": "DOC-KLAC-10-K-2025/IMG-KLAC-klac-20250630_g1", "company": "KLA", "kind": "stock",
     "series": [("KLA", ["kla"], 487.89), ("S&P 500", ["s&p", "s p 500", "500"], 215.89),
                ("PHLX Semiconductor", ["phlx", "semiconductor", "sox"], 295.18)]},
    {"asset": "DOC-KLAC-10-K-2026/IMG-KLAC-klac-20260630_g1", "company": "KLA", "kind": "stock",
     "series": [("KLA", ["kla"], 978.58), ("S&P 500", ["s&p", "s p 500", "500"], 187.57),
                ("PHLX Semiconductor", ["phlx", "semiconductor", "sox"], 449.45)]},
    {"asset": "DOC-NVDA-10-K-2025/IMG-NVDA-nvda-20250126_g2", "company": "NVIDIA", "kind": "stock",
     "series": [("NVIDIA", ["nvidia"], 2287.06), ("S&P 500", ["s&p", "500"], 200.32),
                ("Nasdaq 100", ["nasdaq"], 248.12)]},
    {"asset": "DOC-INTC-10-K-2025/IMG-INTC-intc-20241228_g22", "company": "Intel", "kind": "stock",
     "series": [("Intel", ["intel"], 50), ("S&P 100", ["s&p 100", "100 index", "sp 100"], 219),
                ("S&P 500", ["s&p 500 index", "s&p 500"], 199), ("S&P 500 IT", ["it index", " it"], 306),
                ("SOX", ["sox", "semiconductor", "phlx"], 294)]},
    {"asset": "DOC-MU-10-K-2024/IMG-MU-mu-20240829_g15", "company": "Micron", "kind": "stock",
     "series": [("Micron", ["micron"], 217), ("S&P 500", ["s&p", "500"], 209),
                ("SOX", ["sox", "semiconductor", "philadelphia"], 367)]},
    {"asset": "DOC-LRCX-10-K-2025/IMG-LRCX-lrcx-20250629_g1", "company": "Lam Research", "kind": "stock",
     "series": [("Lam Research", ["lam"], 340.09), ("PHLX Semiconductor TR", ["semiconductor", "phlx", "philadelphia"], 306.52),
                ("Nasdaq Composite TR", ["nasdaq"], 215.81), ("S&P 500 TR", ["s&p", "500"], 221.32)]},
    {"asset": "DOC-AVGO-10-K-2024/IMG-AVGO-avgo-20241103_g1", "company": "Broadcom", "kind": "stock",
     "series": [("Broadcom", ["broadcom"], 661.00), ("S&P 500", ["s&p", "500"], 202.39),
                ("NASDAQ 100", ["nasdaq"], 255.89)]},
    {"asset": "DOC-AMD-10-K-2025/IMG-AMD-amd-20241228_g2", "company": "AMD", "kind": "stock",
     "series": [("AMD", ["amd", "advanced micro"], 271), ("S&P 500 Semiconductors", ["semiconductor"], 537),
                ("S&P 500", ["s&p 500 index", "s&p 500", "500"], 199)]},
    # Pay versus performance (latest fiscal year): values printed on the chart (NVIDIA, Intel) or not (AMD)
    {"asset": "DOC-NVDA-DEF14A-2025/IMG-NVDA-nvda-20250512_g24", "company": "NVIDIA", "kind": "pvp",
     "truth": {"ceo_cap_millions": 344.2, "company_tsr": 2287.07, "peer_tsr": 238.19}},
    {"asset": "DOC-INTC-DEF14A-2025/IMG-INTC-intc-20250327_g133", "company": "Intel", "kind": "pvp",
     # several CEOs in 2024 (Gelsinger, then interim co-CEOs): only the two TSR values are scored
     "truth": {"company_tsr": 38.30, "peer_tsr": 305.54}},
    {"asset": "DOC-AMD-DEF14A-2025/IMG-AMD-g869673g01p30", "company": "AMD", "kind": "pvp",
     "truth": {"ceo_cap_millions": -18.65, "company_tsr": 271, "peer_tsr": 537}},
]

STOCK_PROMPT = (
    "This image is the five-year stock performance graph from {company}'s annual report: each line shows "
    "the value of $100 invested at the start. List EVERY line in the legend and the value of its LAST data "
    "point, read against the y-axis for that line's own marker (lines that end close together have similar "
    "values; never reuse another line's value). Return JSON: "
    '{{"series": [{{"name": "<legend label>", "last_value": <number>}}]}}'
)
PVP_PROMPT = (
    "This image is the pay-versus-performance chart from {company}'s proxy statement (bars: compensation "
    "actually paid, CAP; lines: total shareholder return, TSR, as the value of $100 invested). For the MOST "
    "RECENT fiscal year shown, read: the CEO's compensation actually paid in millions of dollars (negative if "
    "below zero), the company's TSR value and the peer group / index TSR value. Return JSON: "
    '{{"year": "<fiscal year>", "ceo_cap_millions": <number>, "company_tsr": <number>, "peer_tsr": <number>}}'
)


def _num(v: object) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        neg = "(" in v or v.strip().startswith("-")
        m = re.search(r"[\d,]+(?:\.\d+)?", v)
        if m:
            x = float(m.group(0).replace(",", ""))
            return -x if neg else x
    return None


def _norm(s: str) -> str:
    return " " + re.sub(r"[^a-z0-9&]+", " ", s.lower()).strip() + " "


def score_stock(item: dict, parsed: dict) -> dict:
    """Match each true series to the model's series by name; absolute % error of the last value."""
    rows = [(str(s.get("name", "")), _num(s.get("last_value"))) for s in (parsed.get("series") or [])
            if isinstance(s, dict)]
    used, results = set(), []
    # Most specific aliases first, so "S&P 500 IT" doesn't take "S&P 500"
    for label, aliases, truth in sorted(item["series"], key=lambda x: -max(len(a) for a in x[1])):
        match = None
        for i, (name, val) in enumerate(rows):
            if i in used:
                continue
            n = _norm(name)
            if any(_norm(a).strip() in n for a in aliases):
                if label == "S&P 500" and (" it " in n or " 100 " in n.replace(" 500 ", " ")):
                    continue
                match = i
                break
        if match is None:
            results.append({"series": label, "truth": truth, "read": None, "ape": None})
            continue
        used.add(match)
        val = rows[match][1]
        ape = abs(val - truth) / abs(truth) if val is not None and truth else None
        results.append({"series": label, "truth": truth, "read": val, "ape": None if ape is None else round(ape, 3)})
    return {"values": results}


def score_pvp(item: dict, parsed: dict) -> dict:
    results = []
    for key, truth in item["truth"].items():
        val = _num(parsed.get(key))
        ape = abs(val - truth) / abs(truth) if val is not None else None
        results.append({"series": key, "truth": truth, "read": val, "ape": None if ape is None else round(ape, 3)})
    return {"values": results, "year": parsed.get("year")}


async def read_chart(model: str, item: dict) -> dict:
    path = settings.images_path / f"{item['asset']}.png"
    prompt = (STOCK_PROMPT if item["kind"] == "stock" else PVP_PROMPT).format(company=item["company"])
    vlm = OllamaProvider(model=model, num_ctx=settings.vision_num_ctx, think=False)
    started = time.time()
    raw, parsed, error = "", {}, None
    try:
        raw = await vlm.generate(prompt=prompt, images=[_encode_image(path)], json_mode=True,
                                 temperature=0.0, max_tokens=500, keep_alive="5m")
        parsed, _ = parse_json_object(raw)
    except Exception as e:  # unreadable output counts as a miss
        error = str(e)[:200]
    scored = score_stock(item, parsed) if item["kind"] == "stock" else score_pvp(item, parsed)
    return {"model": model, "asset": item["asset"], "kind": item["kind"], "seconds": round(time.time() - started, 1),
            "valid_json": error is None and bool(parsed), "error": error, "raw": raw[:800], **scored}


def summarize(rows: list[dict]) -> dict:
    vals = [v for r in rows for v in r["values"]]
    apes = [v["ape"] for v in vals if v["ape"] is not None]
    return {
        "charts": len(rows),
        "valid_json_rate": round(sum(r["valid_json"] for r in rows) / len(rows), 2),
        "values_scored": len(vals),
        "values_found": len(apes),
        "within_5pct": round(sum(a <= 0.05 for a in apes) / len(vals), 2) if vals else None,
        "within_15pct": round(sum(a <= 0.15 for a in apes) / len(vals), 2) if vals else None,
        "median_abs_pct_error": round(100 * statistics.median(apes), 1) if apes else None,
        "seconds_per_chart": round(statistics.mean(r["seconds"] for r in rows), 1),
    }


async def unload_all() -> None:
    """Unload every model Ollama holds, so each vision model starts from the same VRAM baseline."""
    async with httpx.AsyncClient(base_url=settings.ollama_base_url, timeout=60) as client:
        loaded = (await client.get("/api/ps")).json().get("models") or []
        for m in loaded:
            await client.post("/api/generate", json={"model": m["name"], "keep_alive": 0})
    if loaded:
        await asyncio.sleep(3)


def side_by_side(rows: list[dict], models: list[str]) -> str:
    """Markdown table: one row per chart value, the true value next to each model's reading."""
    by = {(r["model"], r["asset"], v["series"]): v for r in rows for v in r["values"]}
    head = "| Chart | Value | True | " + " | ".join(models) + " |\n|---|---|---|" + "---|" * len(models) + "\n"
    lines = []
    read_assets = {r["asset"] for r in rows}
    for item in ITEMS:
        if item["asset"] not in read_assets:
            continue
        truths = ({s[0]: s[2] for s in item["series"]} if item["kind"] == "stock" else item["truth"])
        for name, truth in truths.items():
            cells = []
            for m in models:
                v = by.get((m, item["asset"], name))
                cells.append("—" if not v or v["read"] is None else
                             f"{v['read']:g} ({100 * v['ape']:.0f}%)" if v["ape"] is not None else f"{v['read']:g}")
            lines.append(f"| {item['asset'].split('/')[0][4:]} {item['kind']} | {name} | {truth:g} | "
                         + " | ".join(cells) + " |")
    return head + "\n".join(lines) + "\n\n(reading, absolute % error vs the filing's table; — = not read)\n"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", nargs="+", required=True)
    args = parser.parse_args()

    out_dir = ROOT / "backend" / "eval" / "results" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_vision")
    out_dir.mkdir(parents=True, exist_ok=True)
    all_rows, report = [], {}
    for model in args.models:
        await unload_all()
        llm_stats.reset()
        with ResourceMonitor() as mon:
            rows = []
            for item in ITEMS:
                r = await read_chart(model, item)
                rows.append(r)
                print(f"{model:14} {item['asset'].split('/')[-1]:34} json={r['valid_json']} {r['seconds']:>5}s "
                      + " ".join(f"{v['series'][:10]}={v['read']}/{v['truth']}" for v in r["values"]), flush=True)
        report[model] = {"stock": summarize([r for r in rows if r["kind"] == "stock"]),
                         "pvp": summarize([r for r in rows if r["kind"] == "pvp"]),
                         "all": summarize(rows), "resources": mon.report(),
                         "tokens": llm_stats.summarize(llm_stats.snapshot())}
        all_rows += rows
    await unload_all()
    (out_dir / "readings.json").write_text(json.dumps({"summary": report, "readings": all_rows}, indent=1),
                                           encoding="utf-8")
    (out_dir / "side_by_side.md").write_text(side_by_side(all_rows, args.models), encoding="utf-8")
    print(json.dumps({m: {k: v for k, v in r.items() if k in ("stock", "pvp", "all")} for m, r in report.items()},
                     indent=1))
    print(f"\nResults: {out_dir}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())

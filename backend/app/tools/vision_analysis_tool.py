"""
Vision analysis tool — reads the charts embedded in the filings.

question (+ optional asset_id / document_id) → pick the relevant chart →
ask a local vision-language model (Qwen2.5-VL via Ollama) → answer +
confidence + chart provenance (asset_id, document, page).

The charts come from scripts/extract_filing_images.py: the images each
EDGAR HTML filing references (10-K stock-performance graphs, proxy
pay-versus-performance charts, …), stored as data/images/<doc>/<asset_id>.png
with a JSON sidecar (company, ticker, filing, asset_type, caption, page).

Chart selection is deterministic: the company named in the question (never a
chart of another company — the same leak rule as decomposition and Cypher),
then the chart type the question asks about, caption overlap, a year named in
the question, and the latest filing.
"""

from __future__ import annotations

import base64
import io
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config.settings import settings
from app.models.retrieval import SourceReference, ToolName, ToolResult
from app.utils.logging import get_logger

logger = get_logger(__name__)

# Largest side sent to the VLM — keeps image tokens well inside num_ctx
_MAX_SIDE = 1024

_STOCK_CUES = re.compile(
    r"stock performance|performance graph|total (?:share|stock)holder return|cumulative (?:total )?return|"
    r"\bTSR\b|stock price|share price|\$100|investment|index|indices|s&p|nasdaq|sox\b|peer group",
    re.IGNORECASE,
)
_PAY_CUES = re.compile(
    r"pay versus performance|pay vs\.? performance|compensation actually paid|(?-i:\bCAP\b)|executive pay|"
    r"compensation|pay mix|target pay|salary|bonus",
    re.IGNORECASE,
)
_REFUSAL = re.compile(
    r"\b(cannot|can't|unable to|not (?:shown|visible|possible|clear|legible|provided|included)|"
    r"does not (?:show|contain|include|provide)|no (?:data|information))\b",
    re.IGNORECASE,
)
_STOP = {
    "the", "a", "an", "of", "in", "on", "and", "or", "to", "for", "what", "which", "how", "does", "did",
    "is", "are", "was", "were", "show", "shows", "chart", "graph", "its", "their", "by", "from", "with",
}


def _find_visual_assets(
    document_id: Optional[str] = None,
    asset_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Chart metadata from the JSON sidecars in data/images/<document_id>/."""
    images_base = settings.images_path
    assets: List[Dict[str, Any]] = []

    if not images_base.exists():
        return assets

    if document_id:
        search_dirs = [images_base / document_id]
    else:
        search_dirs = [d for d in images_base.iterdir() if d.is_dir()]

    for doc_dir in search_dirs:
        if not doc_dir.exists():
            continue

        for json_file in doc_dir.glob("*.json"):
            try:
                metadata = json.loads(json_file.read_text(encoding="utf-8"))
                if asset_id and metadata.get("asset_id") != asset_id:
                    continue
                assets.append(metadata)
            except (json.JSONDecodeError, IOError):
                continue

        # Images without a sidecar still count, with minimal metadata
        for img_file in doc_dir.glob("*.png"):
            if img_file.with_suffix(".json").exists():
                continue
            if asset_id and img_file.stem != asset_id:
                continue
            assets.append({
                "asset_id": img_file.stem,
                "document_id": doc_dir.name,
                "image_path": str(img_file),
                "asset_type": "figure",
                "caption": "",
            })

    return assets


_ASSETS_CHECK_TTL_S = 300.0
_assets_check: Dict[str, Any] = {"at": 0.0, "available": False}


def vision_assets_available() -> bool:
    """True if any visual asset exists on disk (cached for a few minutes).

    The escalation cascade uses this to skip the vision tool when there is
    nothing it could analyse.
    """
    now = time.time()
    if now - _assets_check["at"] > _ASSETS_CHECK_TTL_S:
        _assets_check["available"] = bool(_find_visual_assets())
        _assets_check["at"] = now
    return bool(_assets_check["available"])


def wanted_asset_type(question: str) -> Optional[str]:
    """Chart type the question asks about, or None when it doesn't say."""
    pay, stock = bool(_PAY_CUES.search(question)), bool(_STOCK_CUES.search(question))
    if pay:
        return "pay_vs_performance_chart"
    if stock:
        return "stock_performance_chart"
    return None


_CHART_WORDS = re.compile(
    r"\b(charts?|graphs?|plot|the line|lines? end|y-axis|total (?:shareholder |stockholder )?return|"
    r"cumulative (?:total )?return|tsr|pay versus performance|compensation actually paid)\b",
    re.IGNORECASE,
)


def is_chart_question(question: str) -> bool:
    """Is this about a chart the filings contain? (Escalation sends nothing else to vision.)"""
    return bool(_CHART_WORDS.search(question))


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9&-]{2,}", text.lower()) if w not in _STOP}


def select_asset(question: str, assets: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The chart that best matches the question, or None.

    A company named in the question restricts the candidates to its charts;
    if it has none, nothing is returned (never another company's chart).
    """
    from app.tools.leadership_query import companies_in

    tickers = companies_in(question)
    if tickers:
        assets = [a for a in assets if a.get("ticker") in tickers]
    if not assets:
        return None

    wanted = wanted_asset_type(question)
    q_words = _words(question)
    years = set(re.findall(r"\b(20\d\d)\b", question))

    def score(a: Dict[str, Any]) -> tuple[float, str, str]:
        s = 0.0
        a_type = a.get("asset_type", "")
        if wanted and a_type == wanted:
            s += 3.0
            # The 10-K graph is the canonical stock-performance chart
            if wanted == "stock_performance_chart" and a.get("filing_type") == "10-K":
                s += 1.0
        elif a_type in ("stock_performance_chart", "pay_vs_performance_chart"):
            s += 0.5
        overlap = len(q_words & _words(f"{a.get('caption', '')} {a.get('section', '')}"))
        s += min(overlap, 5) * 0.3
        if years and any(y in f"{a.get('filing_date', '')} {a.get('caption', '')}" for y in years):
            s += 1.0
        return (s, a.get("filing_date", ""), a.get("asset_id", ""))

    return max(assets, key=score)


def _resolve_image(image_path: str) -> Optional[Path]:
    if not image_path:
        return None
    p = Path(image_path)
    if not p.is_absolute():
        p = settings.images_path / p
    return p if p.exists() else None


def _encode_image(path: Path) -> str:
    """Base64 PNG, downscaled so the longest side is at most _MAX_SIDE."""
    from PIL import Image

    with Image.open(path) as img:
        img = img.convert("RGB")
        if max(img.size) > _MAX_SIDE:
            img.thumbnail((_MAX_SIDE, _MAX_SIDE))
        buf = io.BytesIO()
        img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _vision_prompt(question: str, asset: Dict[str, Any], context: str) -> str:
    who = asset.get("company") or asset.get("ticker") or "the company"
    filing = f"{asset.get('filing_type', 'filing')} filed {asset.get('filing_date', '')}".strip()
    parts = [
        f"This image is a chart from {who}'s {filing}.",
        f"Text printed next to it in the filing: {asset.get('caption', '')[:400]}",
    ]
    if context:
        parts.append(f"Earlier findings: {context[:600]}")
    parts += [
        f"Question: {question}",
        "Read the answer from the chart itself. First list each series in the legend on its own line as "
        "'<series>: <value at the last point>', reading each value against the y-axis for THAT series' "
        "own marker (lines that end close together have similar values; never reuse another series' value). "
        "Then answer the question in 1-3 sentences. If the chart does not show what is asked, say so plainly.",
    ]
    return "\n\n".join(parts)


def _confidence(answer: str, asset: Dict[str, Any], question: str) -> float:
    """Heuristic tool confidence; the LLM confidence scorer rates it again afterwards."""
    if not answer.strip():
        return 0.0
    conf = 0.75 if re.search(r"\d", answer) else 0.55
    if _REFUSAL.search(answer):
        conf = 0.3
    wanted = wanted_asset_type(question)
    if wanted and asset.get("asset_type") != wanted:
        conf -= 0.15
    # Dense bar-and-line pay-versus-performance charts are misread by a small VLM;
    # below the threshold, escalation adds the proxy's table with the exact figures
    if asset.get("asset_type") == "pay_vs_performance_chart":
        conf = min(conf, 0.55)
    return max(0.0, min(conf, 0.9))


def _vision_model_name() -> str:
    from app.llm.provider import resolve_role

    return resolve_role("vision").model


async def _ask_vlm(prompt: str, image_b64: str) -> str:
    from app.llm.provider import get_vision_provider

    vlm = get_vision_provider()
    # keep_alive (Ollama) unloads the vision model soon after, freeing VRAM for the text model
    return await vlm.generate(prompt=prompt, temperature=0.0, max_tokens=350, images=[image_b64], keep_alive="2m")


async def run_vision_analysis(
    question: str,
    asset_id: Optional[str] = None,
    image_path: Optional[str] = None,
    document_id: Optional[str] = None,
    caption: Optional[str] = None,
    context: str = "",
) -> ToolResult:
    """Answer a question from the most relevant chart in the filings.

    Args:
        question: The question about a chart
        asset_id: Specific asset to analyse (skips selection)
        image_path: Direct path to an image file (skips selection)
        document_id: Restrict selection to one filing
        caption: Caption for an image given by path
        context: Findings from prior sub-questions

    Returns:
        ToolResult with the VLM's reading, confidence and chart provenance
    """
    start_time = time.time()

    def _result(content: str, conf: float, refs: List[SourceReference], meta: Dict[str, Any]) -> ToolResult:
        return ToolResult(
            content=content,
            source_refs=refs,
            raw_confidence=conf,
            latency_ms=(time.time() - start_time) * 1000,
            tool_name=ToolName.VISION_ANALYSIS,
            metadata=meta,
        )

    try:
        # 1. Pick the chart
        if image_path and Path(image_path).exists():
            asset: Optional[Dict[str, Any]] = {
                "asset_id": asset_id or Path(image_path).stem,
                "document_id": document_id or "",
                "image_path": image_path,
                "asset_type": "figure",
                "caption": caption or "",
                "page_number": 0,
            }
        else:
            candidates = _find_visual_assets(document_id=document_id, asset_id=asset_id)
            asset = candidates[0] if asset_id and candidates else select_asset(question, candidates)

        if asset is None:
            logger.info("vision_no_assets_found", document_id=document_id, asset_id=asset_id)
            return _result(
                "No chart in the indexed filings matches this question (for the company it names). "
                "Use text search for the filing's description instead.",
                0.0, [], {"status": "no_assets_found", "document_id": document_id, "asset_id": asset_id},
            )

        a_id = asset.get("asset_id", "")
        doc_id = asset.get("document_id", "")
        page = int(asset.get("page_number") or 0)
        a_type = asset.get("asset_type", "figure")
        a_caption = caption or asset.get("caption", "")
        source_ref = SourceReference(
            source_type="chart",
            document_id=doc_id,
            page=page,
            asset_id=a_id,
            filing_type=asset.get("filing_type", ""),
        )
        header = (
            f"Chart {a_id} ({a_type.replace('_', ' ')}) from {asset.get('company', doc_id)} "
            f"{asset.get('filing_type', '')} filed {asset.get('filing_date', '')}, page {page} "
            f"(values read from the chart image by {_vision_model_name()}; approximate)"
        )
        meta: Dict[str, Any] = {
            "asset_id": a_id, "asset_type": a_type, "document_id": doc_id, "page": page,
            "has_caption": bool(a_caption), "vision_model": _vision_model_name(),
        }

        # 2. Read it with the vision model
        img = _resolve_image(asset.get("image_path", ""))
        meta["has_image"] = img is not None
        if img is None:
            return _result(f"{header}: the image file is missing. Caption: {a_caption}", 0.1, [source_ref], meta)

        try:
            answer = (await _ask_vlm(_vision_prompt(question, {**asset, "caption": a_caption}, context),
                                     _encode_image(img))).strip()
        except Exception as e:  # model not pulled, Ollama down, non-Ollama provider
            logger.warning("vision_model_unavailable", model=_vision_model_name(), error=str(e))
            meta["vlm_error"] = str(e)
            return _result(
                f"{header}. The vision model could not read the image; caption from the filing: {a_caption}",
                0.3 if a_caption else 0.1, [source_ref], meta,
            )

        conf = _confidence(answer, asset, question)
        logger.info("vision_analysis_complete", asset_id=a_id, asset_type=a_type, confidence=conf,
                    answer_length=len(answer))
        return _result(f"{header}:\n{answer}", conf, [source_ref], meta)

    except Exception as e:
        logger.error("vision_analysis_error", error=str(e))
        return _result(f"Vision analysis error: {e}", 0.0, [], {"error": str(e)})

"""
Vision tool: chart selection, image hand-off to the VLM, and fallbacks.

The vision model is mocked — these tests pin down which chart is chosen
(company named in the question, chart type, latest filing), that the image
reaches the model as base64, and that provenance points at the chart.
"""

import base64
import json

import pytest
from PIL import Image

import app.tools.vision_analysis_tool as vt
from app.config.settings import settings
from app.models.retrieval import ToolName


def _asset(tmp_path, doc, asset_id, ticker, company, filing_type, date, asset_type, caption=""):
    folder = tmp_path / doc
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1400, 700), "white").save(folder / f"{asset_id}.png")
    meta = {
        "asset_id": asset_id, "document_id": doc, "company": company, "ticker": ticker,
        "filing_type": filing_type, "filing_date": date, "asset_type": asset_type,
        "caption": caption, "section": "", "page_number": 31, "image_path": f"{doc}/{asset_id}.png",
    }
    (folder / f"{asset_id}.json").write_text(json.dumps(meta), encoding="utf-8")
    return meta


@pytest.fixture
def charts(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "images_dir", str(tmp_path))
    _asset(tmp_path, "DOC-NVDA-10-K-2025", "IMG-NVDA-g1", "NVDA", "NVIDIA", "10-K", "2025-02-26",
           "stock_performance_chart", "cumulative total return $100 invested S&P 500 Nasdaq-100")
    _asset(tmp_path, "DOC-NVDA-10-K-2026", "IMG-NVDA-g2", "NVDA", "NVIDIA", "10-K", "2026-02-25",
           "stock_performance_chart", "cumulative total return $100 invested S&P 500 Nasdaq-100")
    _asset(tmp_path, "DOC-NVDA-DEF14A-2026", "IMG-NVDA-pvp", "NVDA", "NVIDIA", "DEF-14A", "2026-05-01",
           "pay_vs_performance_chart", "compensation actually paid versus TSR")
    _asset(tmp_path, "DOC-INTC-10-K-2026", "IMG-INTC-g1", "INTC", "Intel", "10-K", "2026-01-30",
           "stock_performance_chart", "cumulative total return")
    return tmp_path


class TestSelection:
    def test_named_company_latest_10k_performance_graph(self, charts):
        a = vt.select_asset("What does NVIDIA's stock performance graph show?", vt._find_visual_assets())
        assert a["asset_id"] == "IMG-NVDA-g2"

    def test_pay_question_picks_pay_versus_performance_chart(self, charts):
        a = vt.select_asset("How did compensation actually paid to NVIDIA's CEO track TSR?",
                            vt._find_visual_assets())
        assert a["asset_id"] == "IMG-NVDA-pvp"

    def test_year_in_question_prefers_that_filing(self, charts):
        a = vt.select_asset("What did NVIDIA's 2025 stock performance graph show?", vt._find_visual_assets())
        assert a["asset_id"] == "IMG-NVDA-g1"

    def test_never_another_companys_chart(self, charts):
        assert vt.select_asset("What does AMD's stock performance graph show?", vt._find_visual_assets()) is None

    def test_wanted_type(self):
        assert vt.wanted_asset_type("cumulative total shareholder return vs the S&P 500") == "stock_performance_chart"
        assert vt.wanted_asset_type("pay versus performance") == "pay_vs_performance_chart"
        assert vt.wanted_asset_type("market cap of the company") is None


class TestRun:
    async def test_image_goes_to_the_vlm_and_provenance_is_the_chart(self, charts, monkeypatch):
        seen = {}

        async def fake_vlm(prompt, image_b64):
            seen["prompt"], seen["image"] = prompt, image_b64
            return "NVIDIA's line ends at $1,850 versus $190 for the S&P 500."

        monkeypatch.setattr(vt, "_ask_vlm", fake_vlm)
        r = await vt.run_vision_analysis("What does NVIDIA's stock performance graph show?")

        assert r.tool_name == ToolName.VISION_ANALYSIS
        assert "$1,850" in r.content and "IMG-NVDA-g2" in r.content
        assert r.raw_confidence >= 0.7
        ref = r.source_refs[0]
        assert (ref.source_type, ref.asset_id, ref.document_id, ref.page) == (
            "chart", "IMG-NVDA-g2", "DOC-NVDA-10-K-2026", 31)
        assert "NVIDIA" in seen["prompt"] and "Question:" in seen["prompt"]
        png = base64.b64decode(seen["image"])
        assert png[:4] == b"\x89PNG"

    async def test_large_images_are_downscaled(self, charts):
        from io import BytesIO
        img = Image.open(BytesIO(base64.b64decode(vt._encode_image(charts / "DOC-NVDA-10-K-2026" / "IMG-NVDA-g2.png"))))
        assert max(img.size) <= 1024

    async def test_refusal_scores_low(self, charts, monkeypatch):
        async def fake_vlm(prompt, image_b64):
            return "The chart does not show revenue."

        monkeypatch.setattr(vt, "_ask_vlm", fake_vlm)
        r = await vt.run_vision_analysis("What does NVIDIA's stock performance graph say about revenue?")
        assert r.raw_confidence <= 0.3

    async def test_model_unavailable_falls_back_to_caption(self, charts, monkeypatch):
        async def broken(prompt, image_b64):
            raise ConnectionError("model not found")

        monkeypatch.setattr(vt, "_ask_vlm", broken)
        r = await vt.run_vision_analysis("What does NVIDIA's stock performance graph show?")
        assert "cumulative total return" in r.content
        assert r.raw_confidence == 0.3 and r.metadata["vlm_error"]
        assert r.source_refs[0].asset_id == "IMG-NVDA-g2"

    async def test_no_chart_for_company(self, charts, monkeypatch):
        async def never(prompt, image_b64):
            raise AssertionError("VLM must not be called")

        monkeypatch.setattr(vt, "_ask_vlm", never)
        r = await vt.run_vision_analysis("What does AMD's stock performance graph show?")
        assert r.raw_confidence == 0.0 and r.source_refs == []
        assert r.metadata["status"] == "no_assets_found"

    async def test_explicit_asset_id(self, charts, monkeypatch):
        async def fake_vlm(prompt, image_b64):
            return "Two lines, 2021-2025."

        monkeypatch.setattr(vt, "_ask_vlm", fake_vlm)
        r = await vt.run_vision_analysis("What does it show?", asset_id="IMG-INTC-g1")
        assert r.source_refs[0].asset_id == "IMG-INTC-g1"


class TestProvider:
    async def test_images_and_keep_alive_reach_the_ollama_payload(self, monkeypatch):
        from app.llm.ollama_provider import OllamaProvider

        sent = {}

        class Resp:
            def raise_for_status(self):
                pass

            def json(self):
                return {"response": "ok"}

        async def post(url, json):
            sent.update(json)
            return Resp()

        p = OllamaProvider()
        monkeypatch.setattr(p._client, "post", post)
        await p.generate("q", model="qwen2.5vl:3b", images=["AAAA"], keep_alive="2m")
        assert sent["model"] == "qwen2.5vl:3b" and sent["images"] == ["AAAA"] and sent["keep_alive"] == "2m"

        sent.clear()
        await p.generate("q")
        assert "images" not in sent and "keep_alive" not in sent


async def test_pay_versus_performance_readings_stay_below_threshold(charts, monkeypatch):
    async def fake_vlm(prompt, image_b64):
        return "CAP: $161.6M in FY2025; TSR: $264.8."

    monkeypatch.setattr(vt, "_ask_vlm", fake_vlm)
    r = await vt.run_vision_analysis("How did compensation actually paid to NVIDIA's CEO track TSR?")
    assert r.source_refs[0].asset_id == "IMG-NVDA-pvp"
    assert r.raw_confidence < settings.confidence_threshold
    assert "approximate" in r.content

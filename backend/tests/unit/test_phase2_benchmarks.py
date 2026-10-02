"""
Scoring logic of the Phase 2 benchmarks (scripts/eval_vision.py, scripts/eval_retrieval.py).

The model comparison is only as good as its scoring: chart readings must be
matched to the right legend series ("S&P 500 IT" is not "S&P 500"), and a
retrieval hit needs every key term of the reference answer.
"""

import importlib.util
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ev = _load("eval_vision")
er = _load("eval_retrieval")


def test_items_are_outside_the_frozen_heldout_files():
    heldout_docs = {"DOC-NVDA-10-K-2026", "DOC-INTC-10-K-2026", "DOC-MU-10-K-2025", "DOC-LRCX-10-K-2026",
                    "DOC-AVGO-10-K-2025", "DOC-AMD-10-K-2026", "DOC-INTC-DEF14A-2026", "DOC-NVDA-DEF14A-2026"}
    assert not {i["asset"].split("/")[0] for i in ev.ITEMS} & heldout_docs


def test_stock_series_are_matched_by_name_not_position():
    intel = next(i for i in ev.ITEMS if i["asset"].startswith("DOC-INTC-10-K-2025"))
    parsed = {"series": [
        {"name": "S&P 500 IT Index", "last_value": 300}, {"name": "Intel Corporation", "last_value": "$50"},
        {"name": "S&P 500 Index", "last_value": 205}, {"name": "S&P 100 Index", "last_value": 219},
        {"name": "SOX Index", "last_value": 280},
    ]}
    got = {v["series"]: v["read"] for v in ev.score_stock(intel, parsed)["values"]}
    assert got == {"Intel": 50.0, "S&P 100": 219.0, "S&P 500": 205.0, "S&P 500 IT": 300.0, "SOX": 280.0}


def test_missing_series_and_bad_numbers_count_as_misses():
    kla = ev.ITEMS[0]
    scored = ev.score_stock(kla, {"series": [{"name": "KLA Corporation", "last_value": "about 480"}]})
    by = {v["series"]: v for v in scored["values"]}
    assert by["KLA"]["read"] == 480.0 and abs(by["KLA"]["ape"] - 0.016) < 0.001
    assert by["S&P 500"]["read"] is None and by["S&P 500"]["ape"] is None


def test_pvp_negative_values_and_parentheses():
    amd = next(i for i in ev.ITEMS if i["kind"] == "pvp" and i["company"] == "AMD")
    scored = ev.score_pvp(amd, {"ceo_cap_millions": "($18.0)", "company_tsr": 270, "peer_tsr": 540})
    cap = next(v for v in scored["values"] if v["series"] == "ceo_cap_millions")
    assert cap["read"] == -18.0 and cap["ape"] < 0.05


def test_side_by_side_table_puts_truth_next_to_each_model():
    kla = ev.ITEMS[0]
    rows = [{"model": "m1", "asset": kla["asset"], **ev.score_stock(kla, {"series": [
                {"name": "KLA Corporation", "last_value": 480}]})},
            {"model": "m2", "asset": kla["asset"], **ev.score_stock(kla, {"series": []})}]
    table = ev.side_by_side(rows, ["m1", "m2"])
    assert "| True | m1 | m2 |" in table
    assert "| KLAC-10-K-2025 stock | KLA | 487.89 | 480 (2%) | — |" in table


def test_retrieval_hit_needs_every_key_term():
    assert er.coverage(["Ernst & Young LLP audits it"], ["Ernst & Young|EY"]) == (True, 1.0)
    hit, recall = er.coverage(["TSMC makes our wafers"], ["TSMC", "GlobalFoundries|GF"])
    assert hit is False and recall == 0.5


def test_grace_passages_keep_multi_line_text():
    from app.tools.vector_search_tool import _results_to_text

    content = _results_to_text(
        ["Revenue table\nFiscal 2025: $34.6 billion", "Our auditor is Ernst & Young LLP."],
        [{"document_id": "DOC-MU-10-K-2025", "section": "Item 7"}, {"document_id": "DOC-MU-10-K-2025"}],
        [0.2, 0.3])
    passages = er.split_passages(content)
    assert passages == ["Revenue table\nFiscal 2025: $34.6 billion", "Our auditor is Ernst & Young LLP."]
    assert er.coverage(passages[:1], ["34.6 billion"]) == (True, 1.0)


async def test_rerank_cache_scores_each_pair_once(monkeypatch, tmp_path):
    seen = []

    async def cross_encoder(query, docs):
        seen.append(list(docs))
        return [len(d) / 10 for d in docs]

    monkeypatch.setattr(er.reranker, "rerank_scores", cross_encoder)
    cache = er.RerankCache(tmp_path / "cache.json")
    assert await cache("q", ["aa", "bbb", "aa"]) == [0.2, 0.3, 0.2]      # duplicate scored once
    assert await cache("q", ["bbb", "cccc"]) == [0.3, 0.4]                # only the new pair is scored
    assert await cache("other question", ["aa"]) == [0.2]                 # same passage, new question
    assert seen == [["aa", "bbb"], ["cccc"], ["aa"]]
    stats = cache.take_stats()
    assert stats["rerank_pairs_scored"] == 4 and stats["rerank_cache_hits"] == 2
    cache.save()
    assert len(er.RerankCache(tmp_path / "cache.json").scores) == 4


def test_retrieval_questions_skip_unretrievable_terms():
    qs = er.load_questions()
    assert qs and all(t.lower() != "no" for q in qs for t in q["terms"])
    assert not [q for q in qs if q["id"] == "HO-06"]

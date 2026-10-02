"""
Unit tests never reach external services through the configured defaults.

The configured reranker (RERANK_PROVIDER=llamacpp) is a local server; unit
tests run with reranking off, and tests of the reranker switch it on
themselves (monkeypatching `reranker_enabled` / `rerank_scores`).
"""

import pytest

from app.config.settings import settings


@pytest.fixture(autouse=True)
def _no_rerank_server(monkeypatch):
    monkeypatch.setattr(settings, "rerank_provider", "none")

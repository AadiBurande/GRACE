"""
Unit tests never reach external services through the configured defaults.

The configured reranker (RERANK_PROVIDER=llamacpp) is a local server, and the
role-wording step embeds questions with the embedding model; unit tests run
with both off. Tests of those parts switch them on themselves.
"""

import pytest

from app.config.settings import settings
from app.tools import role_wording


@pytest.fixture(autouse=True)
def _no_rerank_server(monkeypatch):
    monkeypatch.setattr(settings, "rerank_provider", "none")


@pytest.fixture(autouse=True)
def _no_role_embeddings(monkeypatch):
    monkeypatch.setattr(role_wording, "embedding_role", lambda question: None)

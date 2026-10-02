"""
OpenAI provider — the hosted API model when a role resolves to "api" with
API_VENDOR=openai. A thin configuration of the OpenAI-compatible client.
"""

from __future__ import annotations

from typing import Optional

from app.config.settings import settings
from app.llm.openai_compat_provider import OpenAICompatProvider


class OpenAIProvider(OpenAICompatProvider):
    """OpenAI's API (chat completions, embeddings)."""

    def __init__(self, model: Optional[str] = None) -> None:
        key = settings.openai_api_key.get_secret_value()
        if not key:
            raise ValueError("OPENAI_API_KEY not set. Add it to .env, or use a local provider.")
        super().__init__(base_url=settings.openai_base_url, model=model or settings.api_model,
                         api_key=key, vendor="openai",
                         embed_model=settings.embed_model)

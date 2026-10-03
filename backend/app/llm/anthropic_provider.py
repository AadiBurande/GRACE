"""
Anthropic provider — the hosted API model when a role resolves to "api" with
API_VENDOR=anthropic (the default). Text and images through the Messages
API; structured output uses the shared JSON parsing in LLMProvider.
Anthropic has no embeddings endpoint — the embedding role stays local.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from app.config.settings import settings
from app.llm import stats
from app.llm.provider import LLMProvider


class AnthropicProvider(LLMProvider):
    """Claude through the Anthropic Messages API."""

    def __init__(self, model: Optional[str] = None, client: Any = None) -> None:
        self.api_key = settings.anthropic_api_key.get_secret_value()
        if not self.api_key and client is None:
            raise ValueError("ANTHROPIC_API_KEY not set. Add it to .env, or use a local provider.")
        self.model = model or settings.api_model
        if client is None:
            from anthropic import AsyncAnthropic
            client = AsyncAnthropic(api_key=self.api_key)
        self._client = client

    @property
    def provider_name(self) -> str:
        return "anthropic"

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        content: List[Dict[str, Any]] = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img}}
            for img in kwargs.get("images") or []
        ]
        content.append({"type": "text", "text": prompt})
        if settings.llm_temperature is not None:
            temperature = settings.llm_temperature
        params: Dict[str, Any] = {
            "model": kwargs.get("model", self.model),
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": content}],
        }
        if system_prompt:
            params["system"] = system_prompt
        started = time.time()
        message = await self._client.messages.create(**params)
        usage = getattr(message, "usage", None)
        stats.record_generation(int(getattr(usage, "input_tokens", 0) or 0), 0.0,
                                int(getattr(usage, "output_tokens", 0) or 0), time.time() - started,
                                truncated=getattr(message, "stop_reason", "") == "max_tokens")
        return "".join(getattr(block, "text", "") for block in message.content
                       if getattr(block, "type", "") == "text")

    async def embed(self, texts: List[str], model: Optional[str] = None) -> List[List[float]]:
        raise NotImplementedError("Anthropic has no embeddings API — keep EMBED_PROVIDER local (ollama/llamacpp).")

    async def health_check(self) -> Dict[str, Any]:
        try:
            await self._client.models.list(limit=1)
            return {"status": "healthy", "provider": "anthropic", "model": self.model}
        except Exception as e:  # SDK raises its own error types
            return {"status": "unreachable", "provider": "anthropic", "model": self.model, "error": str(e)}

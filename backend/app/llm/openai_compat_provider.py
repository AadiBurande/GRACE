"""
OpenAI-compatible provider — llama.cpp's server, vLLM, LM Studio, or OpenAI itself.

Speaks the OpenAI REST API over httpx: /chat/completions (text, images,
JSON mode), /embeddings and — on llama.cpp — /rerank. Token timings come
from llama.cpp's "timings" block when present, else from "usage" and the
wall-clock time.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import httpx

from app.config.settings import settings
from app.llm import stats
from app.llm.provider import LLMProvider, strip_thinking
from app.utils.logging import get_logger

logger = get_logger(__name__)

_EMBED_BATCH = 32


class OpenAICompatProvider(LLMProvider):
    """Client for any OpenAI-compatible endpoint (base_url ends in /v1)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        vendor: str = "llamacpp",
        embed_model: Optional[str] = None,
    ) -> None:
        if not base_url:
            raise ValueError("An OpenAI-compatible provider needs a base_url (e.g. http://localhost:8080/v1)")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.vendor = vendor
        self.embedding_model = embed_model or model
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(base_url=self.base_url, headers=headers,
                                         timeout=httpx.Timeout(300.0, connect=10.0))

    @property
    def provider_name(self) -> str:
        return self.vendor

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        images = kwargs.get("images") or []
        content: Any = prompt
        if images:
            content = [{"type": "text", "text": prompt}] + [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img}"}} for img in images
            ]
        messages: List[Dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": content})
        if settings.llm_temperature is not None:
            temperature = settings.llm_temperature
        payload: Dict[str, Any] = {"model": kwargs.get("model", self.model), "messages": messages,
                                   "temperature": temperature}
        if settings.llm_seed is not None:
            payload["seed"] = settings.llm_seed + int(kwargs.get("attempt", 0))   # a retry must be able to differ
        # OpenAI's current models take max_completion_tokens; llama.cpp and others max_tokens
        payload["max_completion_tokens" if self.vendor == "openai" else "max_tokens"] = max_tokens
        if kwargs.get("json_mode") or kwargs.get("format") == "json":
            payload["response_format"] = {"type": "json_object"}

        started = time.time()
        response = await self._client.post("/chat/completions", json=payload)
        response.raise_for_status()
        data = response.json()
        elapsed = time.time() - started
        timings = data.get("timings") or {}
        usage = data.get("usage") or {}
        truncated = (data.get("choices") or [{}])[0].get("finish_reason") == "length"
        if timings:
            stats.record_generation(int(timings.get("prompt_n") or 0), (timings.get("prompt_ms") or 0) / 1000,
                                    int(timings.get("predicted_n") or 0), (timings.get("predicted_ms") or 0) / 1000,
                                    truncated=truncated)
        else:
            stats.record_generation(int(usage.get("prompt_tokens") or 0), 0.0,
                                    int(usage.get("completion_tokens") or 0), elapsed, truncated=truncated)
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
        return strip_thinking(text)

    async def embed(self, texts: List[str], model: Optional[str] = None) -> List[List[float]]:
        out: List[List[float]] = []
        for start in range(0, len(texts), _EMBED_BATCH):
            batch = texts[start:start + _EMBED_BATCH]
            response = await self._client.post("/embeddings", json={"model": model or self.embedding_model,
                                                                    "input": batch})
            response.raise_for_status()
            rows = sorted(response.json().get("data") or [], key=lambda d: d.get("index", 0))
            if len(rows) != len(batch):
                raise ValueError(f"endpoint returned {len(rows)} embeddings for {len(batch)} inputs")
            out.extend(r["embedding"] for r in rows)
        return out

    async def rerank(self, query: str, documents: List[str], model: Optional[str] = None) -> List[float]:
        """Relevance score per document (llama.cpp /rerank), in input order."""
        response = await self._client.post("/rerank", json={"model": model or self.model, "query": query,
                                                            "documents": documents})
        response.raise_for_status()
        scores = [0.0] * len(documents)
        for row in response.json().get("results") or []:
            scores[row["index"]] = float(row.get("relevance_score", row.get("score", 0.0)))
        return scores

    async def health_check(self) -> Dict[str, Any]:
        try:
            response = await self._client.get("/models")
            response.raise_for_status()
            return {"status": "healthy", "provider": self.vendor, "base_url": self.base_url, "model": self.model}
        except httpx.HTTPError as e:
            return {"status": "unreachable", "provider": self.vendor, "base_url": self.base_url, "error": str(e)}

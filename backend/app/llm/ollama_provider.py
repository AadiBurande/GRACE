"""
Ollama provider — local inference through the Ollama REST API.

One instance serves one model role (app.llm.provider): generation model,
embedding model, context size and reasoning ("thinking") mode are set per
instance. Every call records token counts and timings in app.llm.stats.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx

from app.config.settings import settings
from app.llm import stats
from app.llm.provider import LLMProvider, repair_json, strip_thinking  # noqa: F401 (repair_json re-exported)
from app.utils.logging import get_logger

logger = get_logger(__name__)

# Inputs per /api/embed request
_EMBED_BATCH = 32
# model name → supports the "think" parameter (looked up once per process)
_THINKING: Dict[str, bool] = {}


class OllamaProvider(LLMProvider):
    """Ollama provider for local inference."""

    def __init__(
        self,
        model: Optional[str] = None,
        embed_model: Optional[str] = None,
        num_ctx: Optional[int] = None,
        think: Optional[bool] = None,
        options: Optional[Dict[str, Any]] = None,
        embed_num_ctx: Optional[int] = None,
        temperature: Optional[float] = None,
        seed: Optional[int] = None,
    ) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = model or settings.llm_model
        self.embedding_model = embed_model or settings.embed_model
        self.embed_num_ctx = embed_num_ctx or settings.embed_num_ctx
        self.num_ctx = num_ctx or settings.llm_num_ctx
        self.think = settings.llm_think if think is None else think
        self.options = options
        # A role's fixed sampling (None = each call's own temperature); the seed makes it repeatable
        self.temperature = temperature
        self.seed = settings.llm_seed if seed is None else seed
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(300.0, connect=10.0),  # 5 min for structured extraction
        )

    @property
    def provider_name(self) -> str:
        return "ollama"

    async def _supports_thinking(self, model: str) -> bool:
        """Only thinking-capable models (qwen3.5 …) accept the "think" switch."""
        if model not in _THINKING:
            try:
                r = await self._client.post("/api/show", json={"model": model})
                caps: List[str] = []
                if r.status_code == 200:
                    caps = r.json().get("capabilities") or []
                _THINKING[model] = "thinking" in caps
            except (httpx.HTTPError, ValueError, AttributeError):
                _THINKING[model] = False
        return _THINKING[model]

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """Generate text with /api/generate."""
        model = kwargs.get("model", self.model)
        if self.temperature is not None:
            temperature = self.temperature
        options: Dict[str, Any] = {**(self.options or {}),
            "temperature": temperature,
            "num_predict": max_tokens,
            "num_ctx": kwargs.get("num_ctx", self.num_ctx),
        }
        if self.seed is not None:
            # A retry must be able to differ: with one fixed seed it would repeat the failed output.
            # seed + attempt keeps every attempt reproducible.
            options["seed"] = self.seed + int(kwargs.get("attempt", 0))
        if isinstance(kwargs.get("options"), dict):
            options.update(kwargs["options"])

        payload: Dict[str, Any] = {"model": model, "prompt": prompt, "stream": False, "options": options}
        if kwargs.get("json_mode") or kwargs.get("format") == "json":
            payload["format"] = "json"
        elif "format" in kwargs:
            payload["format"] = kwargs["format"]
        if kwargs.get("images"):
            # Base64-encoded images for a vision model (qwen2.5vl, qwen3.5 …)
            payload["images"] = kwargs["images"]
        if "keep_alive" in kwargs:
            # How long Ollama keeps this model loaded afterwards (frees VRAM for the next model)
            payload["keep_alive"] = kwargs["keep_alive"]
        if system_prompt:
            payload["system"] = system_prompt
        if await self._supports_thinking(model):
            payload["think"] = bool(kwargs.get("think", self.think))

        logger.info("ollama_generate_request", model=model, prompt_length=len(prompt))
        try:
            response = await self._client.post("/api/generate", json=payload)
            response.raise_for_status()
            result = response.json()
        except httpx.HTTPStatusError as e:
            logger.error("ollama_generate_error", status=e.response.status_code, detail=str(e))
            raise
        except httpx.ConnectError:
            logger.error("ollama_connection_error", url=self.base_url)
            raise ConnectionError(
                f"Cannot connect to Ollama at {self.base_url}. Is Ollama running? Start it with: ollama serve"
            )

        stats.record_generation(
            prompt_tokens=int(result.get("prompt_eval_count") or 0),
            prompt_seconds=(result.get("prompt_eval_duration") or 0) / 1e9,
            output_tokens=int(result.get("eval_count") or 0),
            output_seconds=(result.get("eval_duration") or 0) / 1e9,
            truncated=result.get("done_reason") == "length",
        )
        text = strip_thinking(result.get("response", "") or "")
        logger.info("ollama_generate_response", model=model, response_length=len(text),
                    eval_count=result.get("eval_count", 0))
        return text

    async def embed(self, texts: List[str], model: Optional[str] = None) -> List[List[float]]:
        """Embeddings with /api/embed, batched."""
        embed_model = model or self.embedding_model
        embeddings: List[List[float]] = []
        for start in range(0, len(texts), _EMBED_BATCH):
            batch = texts[start:start + _EMBED_BATCH]
            try:
                response = await self._client.post("/api/embed", json={
                    "model": embed_model, "input": batch, "options": {"num_ctx": self.embed_num_ctx}})
                response.raise_for_status()
                batch_embeddings = response.json().get("embeddings") or []
                if len(batch_embeddings) != len(batch):
                    raise ValueError(f"Ollama returned {len(batch_embeddings)} embeddings for {len(batch)} inputs")
                embeddings.extend(batch_embeddings)
            except httpx.HTTPStatusError as e:
                logger.error("ollama_embed_error", model=embed_model, status=e.response.status_code)
                raise
            except httpx.ConnectError:
                raise ConnectionError(f"Cannot connect to Ollama at {self.base_url} for embeddings.")
        return embeddings

    async def health_check(self) -> Dict[str, Any]:
        """Check Ollama is running and list available models."""
        try:
            response = await self._client.get("/api/tags")
            response.raise_for_status()
            available = [m.get("name", "") for m in response.json().get("models", [])]
            return {
                "status": "healthy",
                "provider": "ollama",
                "base_url": self.base_url,
                "configured_model": self.model,
                "configured_embedding_model": self.embedding_model,
                "available_models": available,
                "model_available": self.model in available or f"{self.model}:latest" in available,
            }
        except httpx.ConnectError:
            return {"status": "unreachable", "provider": "ollama", "base_url": self.base_url,
                    "error": "Cannot connect to Ollama. Is it running?"}
        except Exception as e:
            return {"status": "error", "provider": "ollama", "error": str(e)}

    async def close(self) -> None:
        """Close the httpx client."""
        await self._client.aclose()

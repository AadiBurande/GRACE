"""
Anthropic provider — stub for hosted LLM evaluation runs.

Same interface as OllamaProvider. Switch with LLM_PROVIDER=anthropic.
Implementation will be filled in for Phase 8 evaluation.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

from pydantic import BaseModel

from app.config.settings import settings
from app.llm.provider import LLMProvider


class AnthropicProvider(LLMProvider):
    """Anthropic LLM provider — for evaluation / hosted fallback.

    Not implemented yet. Will be wired in Phase 8 for benchmark
    runs using Claude 3.5 Sonnet.
    """

    def __init__(self) -> None:
        self.api_key = settings.anthropic_api_key
        self.model = settings.anthropic_model
        if not self.api_key:
            raise ValueError(
                "ANTHROPIC_API_KEY not set. Add it to .env or switch to "
                "LLM_PROVIDER=ollama for local development."
            )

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
        raise NotImplementedError(
            "Anthropic provider will be implemented in Phase 8 for evaluation. "
            "Use LLM_PROVIDER=ollama for development."
        )

    async def generate_structured(
        self,
        prompt: str,
        output_model: Type[BaseModel],
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        retry_on_failure: bool = True,
        **kwargs: Any,
    ) -> BaseModel:
        raise NotImplementedError(
            "Anthropic structured output will be implemented in Phase 8."
        )

    async def embed(
        self,
        texts: List[str],
        model: Optional[str] = None,
    ) -> List[List[float]]:
        raise NotImplementedError(
            "Anthropic does not provide embeddings — use Ollama or OpenAI."
        )

    async def health_check(self) -> Dict[str, Any]:
        return {
            "status": "not_implemented",
            "provider": "anthropic",
            "model": self.model,
            "message": "Anthropic provider is stubbed — use ollama for development.",
        }

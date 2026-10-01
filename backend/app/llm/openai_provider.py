"""
OpenAI provider — stub for hosted LLM evaluation runs.

Same interface as OllamaProvider. Switch with LLM_PROVIDER=openai.
Implementation will be filled in for Phase 8 evaluation.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

from pydantic import BaseModel

from app.config.settings import settings
from app.llm.provider import LLMProvider


class OpenAIProvider(LLMProvider):
    """OpenAI LLM provider — for evaluation / hosted fallback.

    Not implemented yet. Will be wired in Phase 8 for benchmark
    runs using GPT-4o.
    """

    def __init__(self) -> None:
        self.api_key = settings.openai_api_key
        self.model = settings.openai_model
        if not self.api_key:
            raise ValueError(
                "OPENAI_API_KEY not set. Add it to .env or switch to "
                "LLM_PROVIDER=ollama for local development."
            )

    @property
    def provider_name(self) -> str:
        return "openai"

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        raise NotImplementedError(
            "OpenAI provider will be implemented in Phase 8 for evaluation. "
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
            "OpenAI structured output will be implemented in Phase 8."
        )

    async def embed(
        self,
        texts: List[str],
        model: Optional[str] = None,
    ) -> List[List[float]]:
        raise NotImplementedError(
            "OpenAI embeddings will be implemented in Phase 8."
        )

    async def health_check(self) -> Dict[str, Any]:
        return {
            "status": "not_implemented",
            "provider": "openai",
            "model": self.model,
            "message": "OpenAI provider is stubbed — use ollama for development.",
        }

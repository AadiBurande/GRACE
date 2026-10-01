"""
LLM Provider interface — common abstraction for all LLM backends.

All providers sit behind this interface so switching from Ollama (dev)
to OpenAI or Anthropic (evaluation) is a config change (LLM_PROVIDER=...),
never a code change scattered through the app.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Type

from pydantic import BaseModel

from app.config.settings import LLMProviderType, settings


class LLMProvider(ABC):
    """Abstract base class for LLM providers.

    Every provider must implement:
    - generate(): Free-form text generation
    - generate_structured(): Structured output with Pydantic validation
    - embed(): Text embedding
    - health_check(): Verify the provider is reachable
    """

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """Generate a text completion.

        Args:
            prompt: The user prompt
            system_prompt: Optional system message
            temperature: Sampling temperature (0.0 = deterministic)
            max_tokens: Maximum tokens to generate
            **kwargs: Provider-specific arguments

        Returns:
            The generated text content
        """
        ...

    @abstractmethod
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
        """Generate structured output validated against a Pydantic model.

        The LLM is instructed to produce JSON matching the schema.
        Output is Pydantic-validated before return — malformed output
        triggers one retry by default.

        Args:
            prompt: The user prompt
            output_model: Pydantic model class for validation
            system_prompt: Optional system message
            temperature: Should be 0.0 for structured output
            max_tokens: Maximum tokens to generate
            retry_on_failure: Whether to retry once on validation failure
            **kwargs: Provider-specific arguments

        Returns:
            An instance of output_model

        Raises:
            ValueError: If output fails validation after retries
        """
        ...

    @abstractmethod
    async def embed(
        self,
        texts: List[str],
        model: Optional[str] = None,
    ) -> List[List[float]]:
        """Generate embeddings for a list of texts.

        Args:
            texts: List of strings to embed
            model: Optional model override

        Returns:
            List of embedding vectors
        """
        ...

    @abstractmethod
    async def health_check(self) -> Dict[str, Any]:
        """Check if the provider is reachable and models are available.

        Returns:
            Dict with status, provider name, available models, etc.
        """
        ...

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable provider name."""
        ...


def get_llm_provider() -> LLMProvider:
    """Factory that returns the configured LLM provider.

    Reads LLM_PROVIDER from settings and instantiates the
    corresponding provider class.
    """
    provider_type = settings.llm_provider

    if provider_type == LLMProviderType.OLLAMA:
        from app.llm.ollama_provider import OllamaProvider
        return OllamaProvider()
    elif provider_type == LLMProviderType.OPENAI:
        from app.llm.openai_provider import OpenAIProvider
        return OpenAIProvider()
    elif provider_type == LLMProviderType.ANTHROPIC:
        from app.llm.anthropic_provider import AnthropicProvider
        return AnthropicProvider()
    else:
        raise ValueError(f"Unknown LLM provider: {provider_type}")

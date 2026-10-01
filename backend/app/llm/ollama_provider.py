"""
Ollama provider — real implementation for local LLM inference.

Uses httpx to call the Ollama REST API. This is the primary
development provider — zero API cost, zero-latency iteration.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Type

import httpx
from pydantic import BaseModel, ValidationError

from app.config.settings import settings
from app.llm.provider import LLMProvider
from app.utils.logging import get_logger

logger = get_logger(__name__)

# Inputs per /api/embed request
_EMBED_BATCH = 32


def _repair_json(raw: str) -> Optional[str]:
    """Attempt to repair malformed JSON from LLM output.

    Handles common issues:
    - Truncated output (unclosed brackets/braces)
    - Trailing commas before closing brackets
    - Missing commas between objects in arrays

    Returns repaired JSON string, or None if repair is not possible.
    """
    if not raw or not raw.strip():
        return None

    text = raw.strip()

    # Ensure we start with {
    start = text.find("{")
    if start == -1:
        return None
    text = text[start:]

    # Remove trailing non-JSON garbage after the last valid character
    text = text.rstrip()

    # Fix trailing commas before ] or }
    text = re.sub(r",\s*([\]\}])", r"\1", text)

    # Fix missing commas between }{ or }" patterns in arrays
    text = re.sub(r"\}\s*\{", "},{" , text)
    text = re.sub(r'\}\s*"', '},"', text)

    # Count brackets and close any that are open (truncated output)
    open_braces = text.count("{") - text.count("}")
    open_brackets = text.count("[") - text.count("]")

    if open_braces < 0 or open_brackets < 0:
        return None  # More closing than opening — can't fix

    # Close open arrays first, then objects
    text += "]" * open_brackets
    text += "}" * open_braces

    # Validate the repaired JSON
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        return None


class OllamaProvider(LLMProvider):
    """Ollama LLM provider for local inference."""

    def __init__(self) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = settings.ollama_model
        self.embedding_model = settings.ollama_embedding_model
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(300.0, connect=10.0),  # 5 min for structured extraction
        )

    @property
    def provider_name(self) -> str:
        return "ollama"

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """Generate text using Ollama's /api/generate endpoint."""
        options: Dict[str, Any] = {
            "temperature": temperature,
            "num_predict": max_tokens,
            "num_ctx": kwargs.get("num_ctx", settings.ollama_num_ctx),  # Phase 5: configurable via settings
        }
        if "options" in kwargs and isinstance(kwargs["options"], dict):
            options.update(kwargs["options"])

        payload: Dict[str, Any] = {
            "model": kwargs.get("model", self.model),
            "prompt": prompt,
            "stream": False,
            "options": options,
        }

        if "format" in kwargs:
            payload["format"] = kwargs["format"]

        if kwargs.get("images"):
            # Base64-encoded images for a vision model (e.g. qwen2.5vl)
            payload["images"] = kwargs["images"]

        if "keep_alive" in kwargs:
            # How long Ollama keeps this model loaded afterwards (frees VRAM for the text model)
            payload["keep_alive"] = kwargs["keep_alive"]

        if system_prompt:
            payload["system"] = system_prompt

        logger.info(
            "ollama_generate_request",
            model=payload["model"],
            prompt_length=len(prompt),
        )

        try:
            response = await self._client.post("/api/generate", json=payload)
            response.raise_for_status()
            result = response.json()
            generated_text = result.get("response", "")

            logger.info(
                "ollama_generate_response",
                model=payload["model"],
                response_length=len(generated_text),
                eval_count=result.get("eval_count", 0),
            )

            return generated_text

        except httpx.HTTPStatusError as e:
            logger.error("ollama_generate_error", status=e.response.status_code, detail=str(e))
            raise
        except httpx.ConnectError:
            logger.error("ollama_connection_error", url=self.base_url)
            raise ConnectionError(
                f"Cannot connect to Ollama at {self.base_url}. "
                "Is Ollama running? Start it with: ollama serve"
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
        """Generate structured JSON output validated against a Pydantic model.

        Instructs Ollama to output JSON matching the model's schema,
        then validates with Pydantic. Retries once on validation failure.
        """
        schema_json = json.dumps(output_model.model_json_schema(), indent=2)

        structured_prompt = (
            f"{prompt}\n\n"
            f"Respond with ONLY valid JSON matching this schema:\n"
            f"```json\n{schema_json}\n```\n"
            f"Output ONLY the JSON object, no other text."
        )

        structured_system = system_prompt or (
            "You are a precise data extraction assistant. "
            "Always respond with valid JSON matching the requested schema. "
            "Never include explanatory text outside the JSON."
        )

        for attempt in range(2 if retry_on_failure else 1):
            try:
                raw_response = await self.generate(
                    prompt=structured_prompt,
                    system_prompt=structured_system,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    format=kwargs.get("format", "json"),
                    **{k: v for k, v in kwargs.items() if k != "format"},
                )

                # Extract JSON from response (handle markdown code blocks and slice between { and })
                json_str = raw_response.strip()
                if json_str.startswith("```"):
                    lines = json_str.split("\n")
                    json_lines = []
                    in_block = False
                    for line in lines:
                        if line.strip().startswith("```"):
                            in_block = not in_block
                            continue
                        if in_block:
                            json_lines.append(line)
                    json_str = "\n".join(json_lines)

                # Ensure we extract the outer JSON object if wrapped in text
                start_idx = json_str.find("{")
                end_idx = json_str.rfind("}")
                if start_idx != -1 and end_idx != -1 and end_idx >= start_idx:
                    json_str = json_str[start_idx : end_idx + 1]

                # Try parsing, then repair if needed
                try:
                    parsed = json.loads(json_str)
                except json.JSONDecodeError as json_err:
                    # Attempt JSON repair before burning an LLM retry
                    repaired = _repair_json(json_str)
                    if repaired is not None:
                        logger.info(
                            "json_repaired",
                            model_class=output_model.__name__,
                            original_error=str(json_err),
                        )
                        parsed = json.loads(repaired)
                    else:
                        raise json_err

                validated = output_model.model_validate(parsed)

                logger.info(
                    "structured_output_validated",
                    model_class=output_model.__name__,
                    attempt=attempt + 1,
                )
                return validated

            except (json.JSONDecodeError, ValidationError) as e:
                logger.warning(
                    "structured_output_validation_failed",
                    model_class=output_model.__name__,
                    attempt=attempt + 1,
                    error=str(e),
                )
                if attempt == 0 and retry_on_failure:
                    continue
                raise ValueError(
                    f"Failed to produce valid {output_model.__name__} "
                    f"after {attempt + 1} attempts: {e}"
                ) from e

        # Should not reach here, but satisfy type checker
        raise ValueError(f"Failed to produce valid {output_model.__name__}")

    async def embed(
        self,
        texts: List[str],
        model: Optional[str] = None,
    ) -> List[List[float]]:
        """Generate embeddings using Ollama's /api/embed endpoint."""
        embed_model = model or self.embedding_model
        embeddings: List[List[float]] = []

        # /api/embed takes a list of inputs; batching is far faster than one call per text
        for start in range(0, len(texts), _EMBED_BATCH):
            batch = texts[start:start + _EMBED_BATCH]
            try:
                response = await self._client.post(
                    "/api/embed",
                    json={"model": embed_model, "input": batch},
                )
                response.raise_for_status()
                result = response.json()
                # Ollama returns {"embeddings": [[...], ...]} in input order
                batch_embeddings = result.get("embeddings") or []
                if len(batch_embeddings) != len(batch):
                    raise ValueError(
                        f"Ollama returned {len(batch_embeddings)} embeddings for {len(batch)} inputs"
                    )
                embeddings.extend(batch_embeddings)

            except httpx.HTTPStatusError as e:
                logger.error(
                    "ollama_embed_error",
                    model=embed_model,
                    status=e.response.status_code,
                )
                raise
            except httpx.ConnectError:
                raise ConnectionError(
                    f"Cannot connect to Ollama at {self.base_url} for embeddings."
                )

        return embeddings

    async def health_check(self) -> Dict[str, Any]:
        """Check Ollama is running and list available models."""
        try:
            response = await self._client.get("/api/tags")
            response.raise_for_status()
            models_data = response.json()
            available_models = [
                m.get("name", "") for m in models_data.get("models", [])
            ]

            return {
                "status": "healthy",
                "provider": "ollama",
                "base_url": self.base_url,
                "configured_model": self.model,
                "configured_embedding_model": self.embedding_model,
                "available_models": available_models,
                "model_available": self.model in available_models,
            }

        except httpx.ConnectError:
            return {
                "status": "unreachable",
                "provider": "ollama",
                "base_url": self.base_url,
                "error": "Cannot connect to Ollama. Is it running?",
            }
        except Exception as e:
            return {
                "status": "error",
                "provider": "ollama",
                "error": str(e),
            }

    async def close(self) -> None:
        """Close the httpx client."""
        await self._client.aclose()

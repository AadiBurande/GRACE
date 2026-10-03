"""
LLM provider interface and model roles.

All model backends sit behind one interface, and every model GRACE uses is a
configurable *role*:

  llm     planning (decomposition), routing, confidence scoring, Cypher, answers
  vision  chart reading
  embed   vector index + query embeddings (tied to the index — never auto-switched)
  rerank  cross-encoder over retrieval candidates (app/vector/reranker.py)

Providers: "ollama", "llamacpp" (any OpenAI-compatible server) and "api"
(the hosted model in api_vendor / api_model). "auto" — the default for the
llm and vision roles — uses the API model when an API key is configured and
the API answers a health ping, otherwise local Ollama. API reachability is
checked once per process, so one run never mixes models: a later API failure
raises instead of silently falling back.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple, Type

import httpx
from pydantic import BaseModel, ValidationError

from app.config.settings import LLMProviderType, settings
from app.llm import stats
from app.utils.logging import get_logger

logger = get_logger(__name__)

_THINK_BLOCK = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


# ── JSON helpers (shared by every provider) ───────────────────────────────────

def strip_thinking(text: str) -> str:
    """Drop a <think>…</think> block a reasoning model may emit inline."""
    return _THINK_BLOCK.sub("", text).strip() if "<think>" in text else text


def repair_json(raw: str) -> Optional[str]:
    """Repair common JSON damage from LLM output; None if it can't be fixed.

    Handles truncated output (unclosed brackets/braces), trailing commas
    before closing brackets, and missing commas between objects.
    """
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    start = text.find("{")
    if start == -1:
        return None
    text = text[start:].rstrip()
    text = re.sub(r",\s*([\]\}])", r"\1", text)
    text = re.sub(r"\}\s*\{", "},{", text)
    text = re.sub(r'\}\s*"', '},"', text)
    open_braces = text.count("{") - text.count("}")
    open_brackets = text.count("[") - text.count("]")
    if open_braces < 0 or open_brackets < 0:
        return None
    text += "]" * open_brackets + "}" * open_braces
    # Output cut off right after a comma ('{"a": 1,') leaves one before the added closer
    text = re.sub(r",\s*([\]\}])", r"\1", text)
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        return None


def extract_json_text(raw: str) -> str:
    """The JSON object inside a response (strips ``` fences and surrounding chatter)."""
    text = strip_thinking(raw).strip()
    if text.startswith("```"):
        text = "\n".join(ln for ln in text.split("\n") if not ln.strip().startswith("```"))
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end >= start:
        text = text[start:end + 1]
    return text


def parse_json_object(raw: str) -> Tuple[Any, str]:
    """(parsed object, "ok" | "repaired"); raises ValueError if no JSON can be recovered."""
    text = extract_json_text(raw)
    try:
        return json.loads(text), "ok"
    except json.JSONDecodeError as e:
        repaired = repair_json(text)
        if repaired is None:
            raise ValueError(f"no valid JSON in model output: {e}") from e
        return json.loads(repaired), "repaired"


# ── Provider interface ────────────────────────────────────────────────────────

class LLMProvider(ABC):
    """Common interface. Providers implement generate(), embed() and health_check().

    generate() kwargs understood by every provider: json_mode (bool),
    images (list of base64 PNG strings), model (override), keep_alive.
    """

    model: str = ""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable provider name."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """Generate a text completion."""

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
        """JSON output validated against a Pydantic model (one retry by default).

        Every call is recorded in app.llm.stats: valid on the first try,
        valid after deterministic repair, valid on the retry, or failed.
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
        kwargs.pop("format", None)
        last_error: Optional[Exception] = None
        attempts = 2 if retry_on_failure else 1
        for attempt in range(attempts):
            raw = await self.generate(
                prompt=structured_prompt, system_prompt=structured_system,
                temperature=temperature, max_tokens=max_tokens, json_mode=True, attempt=attempt, **kwargs,
            )
            try:
                parsed, how = parse_json_object(raw)
                validated = output_model.model_validate(parsed)
            except (ValueError, ValidationError) as e:
                last_error = e
                logger.warning("structured_output_validation_failed", model_class=output_model.__name__,
                               attempt=attempt + 1, error=str(e)[:300])
                continue
            stats.record_json("retried_ok" if attempt else ("ok" if how == "ok" else "repaired"))
            logger.info("structured_output_validated", model_class=output_model.__name__, attempt=attempt + 1)
            return validated
        stats.record_json("failed")
        raise ValueError(f"Failed to produce valid {output_model.__name__} after {attempts} attempts: {last_error}")

    @abstractmethod
    async def embed(self, texts: List[str], model: Optional[str] = None) -> List[List[float]]:
        """Embedding vectors for texts."""

    @abstractmethod
    async def health_check(self) -> Dict[str, Any]:
        """Whether the provider is reachable and its model available."""


# ── Model roles ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class RoleChoice:
    role: str
    provider: str            # api | ollama | llamacpp
    model: str
    base_url: str = ""
    num_ctx: Optional[int] = None
    vendor: str = ""         # api vendor when provider == "api"
    reason: str = ""


def _api_key() -> str:
    key = settings.anthropic_api_key if settings.api_vendor == "anthropic" else settings.openai_api_key
    return key.get_secret_value() if hasattr(key, "get_secret_value") else (key or "")


@lru_cache(maxsize=1)
def api_reachable() -> bool:
    """An API key is configured and the API answers (checked once per process)."""
    key = _api_key()
    if not key:
        return False
    try:
        if settings.api_vendor == "anthropic":
            r = httpx.get("https://api.anthropic.com/v1/models", params={"limit": 1}, timeout=10,
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        else:
            r = httpx.get(f"{settings.openai_base_url.rstrip('/')}/models", timeout=10,
                          headers={"Authorization": f"Bearer {key}"})
        ok = r.status_code == 200
        logger.info("api_health_check", vendor=settings.api_vendor, status=r.status_code)
        return ok
    except httpx.HTTPError as e:
        logger.warning("api_health_check_failed", vendor=settings.api_vendor, error=str(e))
        return False


def resolve_role(role: str) -> RoleChoice:
    """The provider and model a role uses (pure, apart from the cached API check)."""
    if role == "llm":
        requested, model, base, ctx = settings.llm_provider, settings.llm_model, settings.llm_base_url, settings.llm_num_ctx
    elif role == "vision":
        requested, model, base, ctx = (settings.vision_provider, settings.vision_model,
                                       settings.vision_base_url, settings.vision_num_ctx)
    elif role == "embed":
        requested, model, base, ctx = (settings.embed_provider, settings.embed_model, settings.embed_base_url,
                                       settings.embed_num_ctx)
        if requested == LLMProviderType.AUTO:
            requested = LLMProviderType.OLLAMA   # the index is tied to its embedding model
    else:
        raise ValueError(f"unknown role {role!r}")

    requested = LLMProviderType(requested)
    if requested in (LLMProviderType.AUTO, LLMProviderType.API) and role != "embed":
        if api_reachable():
            return RoleChoice(role, "api", settings.api_model, vendor=settings.api_vendor,
                              reason="API key configured and the API answered")
        why = "no API key configured" if not _api_key() else "API key configured but the API did not answer"
        if requested == LLMProviderType.API:
            logger.warning("api_requested_but_unavailable", role=role, reason=why)
        return RoleChoice(role, "ollama", model, num_ctx=ctx, reason=f"local Ollama ({why})")
    if requested == LLMProviderType.API:   # embeddings through the API: OpenAI
        return RoleChoice(role, "api", model, vendor="openai", reason="configured")
    if requested == LLMProviderType.LLAMACPP:
        return RoleChoice(role, "llamacpp", model, base_url=base, num_ctx=ctx, reason="configured")
    return RoleChoice(role, "ollama", model, num_ctx=ctx, reason="configured")


def _make(choice: RoleChoice, think: Optional[bool] = None) -> LLMProvider:
    if choice.provider == "api":
        if choice.vendor == "anthropic":
            from app.llm.anthropic_provider import AnthropicProvider
            return AnthropicProvider(model=choice.model)
        from app.llm.openai_provider import OpenAIProvider
        return OpenAIProvider(model=choice.model)
    if choice.provider == "llamacpp":
        from app.llm.openai_compat_provider import OpenAICompatProvider
        return OpenAICompatProvider(base_url=choice.base_url, model=choice.model, vendor="llamacpp",
                                    embed_model=choice.model)
    from app.llm.ollama_provider import OllamaProvider
    if choice.role == "embed":
        return OllamaProvider(embed_model=choice.model, embed_num_ctx=choice.num_ctx)
    # The vision role shares the LLM role's sampling when it is the same model
    answer_model = choice.role == "llm" or choice.model == settings.llm_model
    return OllamaProvider(model=choice.model, embed_model=choice.model, num_ctx=choice.num_ctx, think=think,
                          options=settings.llm_options if answer_model else None,
                          temperature=settings.llm_temperature if answer_model else None)


def get_llm_provider() -> LLMProvider:
    """Provider for the LLM role (planning, routing, scoring, Cypher, answers)."""
    return _make(resolve_role("llm"), think=settings.llm_think)


def get_vision_provider() -> LLMProvider:
    """Provider for the vision role (chart reading)."""
    return _make(resolve_role("vision"), think=False)


def get_embedder() -> LLMProvider:
    """Provider for the embedding role; its model must match the vector index."""
    return _make(resolve_role("embed"))


def get_judge_provider() -> LLMProvider:
    """Evaluation judge: a fixed local model (EVAL_JUDGE_MODEL), or the LLM role's model."""
    if not settings.eval_judge_model:
        return get_llm_provider()
    from app.llm.ollama_provider import OllamaProvider
    return OllamaProvider(model=settings.eval_judge_model, num_ctx=settings.llm_num_ctx, think=False,
                          temperature=settings.eval_judge_temperature)


# ── Logging the exact models ──────────────────────────────────────────────────

@lru_cache(maxsize=32)
def _ollama_details(model: str) -> Dict[str, Any]:
    try:
        r = httpx.post(f"{settings.ollama_base_url.rstrip('/')}/api/show", json={"model": model}, timeout=15)
        r.raise_for_status()
        d = r.json()
        det = d.get("details") or {}
        return {
            "family": det.get("family"), "parameter_size": det.get("parameter_size"),
            "quantization": det.get("quantization_level"), "format": det.get("format"),
            "capabilities": d.get("capabilities"),
        }
    except (httpx.HTTPError, ValueError) as e:
        return {"details_error": str(e)}


def describe_models(judge: bool = True) -> Dict[str, Any]:
    """Exact models per role (name, quantisation, provider, context) for result files."""
    out: Dict[str, Any] = {}
    for role in ("llm", "vision", "embed"):
        c = resolve_role(role)
        info: Dict[str, Any] = {k: v for k, v in asdict(c).items() if v not in ("", None) and k != "role"}
        if c.provider == "ollama":
            info.update(_ollama_details(c.model))
        out[role] = info
    out["llm"]["think"] = settings.llm_think
    out["llm"]["options"] = settings.llm_options or "model defaults"
    out["sampling"] = {
        "answer_model": {"temperature": "per call (0.0-0.1)" if settings.llm_temperature is None
                         else settings.llm_temperature, **settings.llm_options, "seed": settings.llm_seed},
        "judge": ({"temperature": settings.eval_judge_temperature, "seed": settings.llm_seed}
                  if settings.eval_judge_model else "same as the answer model"),
    }
    out["embed"].update({
        "collection": settings.chroma_collection_name,
        "query_prefix": settings.embed_query_prefix, "document_prefix": settings.embed_document_prefix,
    })
    out["rerank"] = (
        {"provider": "none"} if settings.rerank_provider == "none" else
        {"provider": settings.rerank_provider, "model": settings.rerank_model,
         "candidates": settings.rerank_candidates, "top_n": settings.rerank_top_n,
         **({"base_url": settings.rerank_base_url, "gguf": settings.rerank_gguf}
            if settings.rerank_provider == "llamacpp" else {})}
    )
    if judge:
        jm = settings.eval_judge_model or out["llm"]["model"]
        out["judge"] = {"model": jm, **({"provider": "ollama", **_ollama_details(jm)} if settings.eval_judge_model
                                       else {"provider": out["llm"]["provider"]})}
    return out

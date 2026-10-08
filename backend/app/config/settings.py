"""
Configuration module — pydantic-settings loading from .env

All application configuration lives here. Secrets stay in .env,
never in source control. Switching LLM providers, adjusting thresholds,
or changing service URLs is always a config change, never a code change.
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_REPO_ROOT = _BACKEND_DIR.parent


class LLMProviderType(str, Enum):
    """Providers a model role can use."""
    AUTO = "auto"            # the API model if an API key is set and the API answers, else Ollama
    API = "api"              # hosted model (api_vendor / api_model)
    OLLAMA = "ollama"
    LLAMACPP = "llamacpp"    # any OpenAI-compatible server (llama.cpp, vLLM, LM Studio …)


class Settings(BaseSettings):
    """Application settings — all values read from environment / .env file.

    .env is read from the repository root and then backend/ (later wins), by
    absolute path: the backend runs from backend/, and a relative ".env" used
    to miss the root file entirely.
    """

    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT / ".env"), str(_BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Model roles ────────────────────────────────────────────────────────────
    # Each role: provider + model (+ base_url for llamacpp, + context size).
    # LLM role: planning (decomposition), routing, confidence scoring, Cypher, answers.
    llm_provider: LLMProviderType = LLMProviderType.AUTO
    # Chosen in Phase 2 (backend/eval/PHASE2_REPORT.md) and fixed for later phases
    llm_model: str = "qwen3.5:4b"            # local model: Ollama tag, or the llama.cpp server's model
    llm_base_url: str = ""                   # llamacpp: e.g. http://localhost:8080/v1
    llm_num_ctx: int = 8192
    llm_think: bool = False                  # reasoning mode, for models that have one (qwen3.5)
    # Sampling of the answer model (LLM role, and the vision role when it is the same model): Qwen's
    # recommended settings for Qwen3.5 in non-thinking mode (model card, "instruct mode, general
    # tasks"), with a fixed seed so a run can be repeated. Temperature 0 was tried first: greedy
    # decoding made the decomposition run to its token limit (3 of 291 calls on the eval set, 2 failed
    # decompositions; 0 of 904 at temperature 0.1) and a retry repeated the same output.
    # None = each call's own temperature (0.0-0.1). All of it is logged in every result file.
    llm_temperature: Optional[float] = 0.7
    llm_seed: Optional[int] = 42
    # Further Ollama sampling options (JSON in .env); repeat_penalty is Ollama's repetition_penalty
    llm_options: Dict[str, Any] = {"top_p": 0.8, "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5,
                                   "repeat_penalty": 1.0}

    # Vision role: chart reading. Same provider rule as the LLM role.
    vision_provider: LLMProviderType = LLMProviderType.AUTO
    # Same model as the LLM role (qwen3.5 is natively multimodal): with equal context
    # sizes Ollama serves both roles from one loaded copy
    vision_model: str = "qwen3.5:4b"
    vision_base_url: str = ""
    vision_num_ctx: int = 8192

    # Embedding role. It is tied to the vector index (a different model needs a
    # re-embed: scripts/reembed_collection.py), so it never switches automatically.
    embed_provider: LLMProviderType = LLMProviderType.OLLAMA   # ollama | llamacpp | api (OpenAI)
    embed_model: str = "embeddinggemma"
    embed_base_url: str = ""
    # Input window of the embedding model. Set explicitly: Ollama otherwise loads
    # some embedding models with their full window (qwen3-embedding: 32768 → 6 GB,
    # partly on the CPU). Chunks are far shorter; longer inputs are truncated.
    embed_num_ctx: int = 2048
    # Task prefixes from the model card (embeddinggemma; nomic-embed-text uses
    # "search_query: " / "search_document: "). "\n" in a value means a newline.
    embed_query_prefix: str = "task: search result | query: "
    embed_document_prefix: str = "title: none | text: "

    # Reranker role: cross-encoder over the top retrieval candidates (applied to
    # baseline and GRACE alike). none | local (sentence-transformers, CPU) | llamacpp (/v1/rerank)
    # llamacpp = bge-reranker-v2-m3 on the GPU behind Ollama's bundled llama-server
    # (app/vector/rerank_server.py starts it); 0.4 s per query vs 12 s on the CPU.
    rerank_provider: str = "llamacpp"
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_base_url: str = "http://127.0.0.1:8091/v1"
    rerank_gguf: str = "gpustack/bge-reranker-v2-m3-GGUF:bge-reranker-v2-m3-Q8_0.gguf"   # repo:file
    rerank_server_exe: str = ""              # empty = the llama-server.exe that ships with Ollama
    rerank_candidates: int = 20
    rerank_top_n: int = 8

    # Hosted API used when a role resolves to "api"
    api_vendor: str = "anthropic"            # anthropic | openai
    api_model: str = "claude-opus-5-5"
    # SecretStr: keys never appear in reprs, logs or test output
    openai_api_key: SecretStr = SecretStr("")
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: SecretStr = SecretStr("")

    # Evaluation judge — not part of GRACE; held fixed across the systems being compared
    eval_judge_model: str = "qwen2.5:7b"     # empty = the LLM role's model
    eval_judge_temperature: float = 0.0      # the judge decodes greedily: same answer, same verdict

    # --- Ollama ---
    ollama_base_url: str = "http://localhost:11434"

    # --- Neo4j ---
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "graphrag_dev_2024"

    # --- ChromaDB ---
    chroma_persist_dir: str = "./data/chroma"
    # One collection per embedding model (scripts/reembed_collection.py); must match embed_model.
    # Kept for reproducing earlier runs: graphrag_chunks (nomic, no prefixes; v1) and
    # graphrag_chunks_v2 (nomic with prefixes; v2, held-out v1, Phase 2 LLM probe).
    chroma_collection_name: str = "graphrag_chunks_embgemma"

    # --- Baseline fallback (Phase 3) ---
    # The plain retrieve-rerank-answer path (mode A's) answers instead of GRACE, logged as its own
    # path (AgentState.answer_path). Measured on the Phase 3 "before" runs (same models):
    # - weak evidence = GRACE verified no claim at all: A 0.75 vs GRACE 0.25 on those 4 questions → on
    #   (a confidence-only trigger, every sub-question < threshold, measured A 0.55 vs GRACE 0.64 → not used)
    baseline_on_weak_evidence: bool = True
    # - a text question about one named company: A 0.87 vs GRACE 0.97 on those 19 questions → off
    baseline_for_plain_text: bool = False

    # --- Confidence Scoring ---
    confidence_threshold: float = 0.70
    max_escalations_per_sq: int = 2
    escalation_log_path: str = "./data/escalation_logs.jsonl"

    # --- Phase 3: Retrieval Quality ---
    # Enable preferred-section boosting for risk/disclosure questions
    retrieval_section_boost: bool = True
    # Preferred section for risk-factor questions
    retrieval_risk_section: str = "Item 1A Risk Factors"
    # The planner names the 10-K sections a text sub-question is searched in first (section_scope.py)
    retrieval_section_scope: bool = True
    # Number of additional results fetched before reranking (overcollect ratio)
    retrieval_overcollect_k: int = 20
    # "Why / how / strategy" questions are phrased unlike filings: also search with a
    # short passage written the way a 10-K would say it (one extra LLM call)
    retrieval_query_expansion: bool = True

    # --- Phase 5: LLM Token Budget (context size: llm_num_ctx) ---
    # Max tokens for synthesis output
    ollama_synthesis_max_tokens: int = 2048
    # Max tokens for decomposition
    ollama_decompose_max_tokens: int = 512
    # Max tokens for confidence scoring
    ollama_confidence_max_tokens: int = 300

    # --- Phase 6: Latency ---
    # Skip the LLM confidence scorer and use raw tool confidence
    skip_llm_confidence: bool = False
    # Cache schema for the duration of one run (saves one LLM call)
    cache_schema: bool = True

    # --- Phase 8: Ablation switches (all on = full system) ---
    # Contribution #1: give decomposition the live graph schema and ground its routing in it
    schema_guided_decomposition: bool = True
    # Contribution #3: expose valid_from/valid_to to Cypher generation (off = graph treated as timeless)
    temporal_graph: bool = True
    # Vision tool available to routing and escalation
    vision_enabled: bool = True

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: List[str] = ["http://localhost:5173", "http://localhost:3000"]
    log_level: str = "INFO"

    # --- Data Paths ---
    data_dir: str = "./data"
    raw_data_dir: str = "./data/raw"
    processed_data_dir: str = "./data/processed"
    images_dir: str = "./data/images"

    # --- SEC EDGAR ---
    sec_user_agent: str = "YourName your.email@example.com"

    @field_validator("embed_query_prefix", "embed_document_prefix", mode="after")
    @classmethod
    def _unescape_newlines(cls, v: str) -> str:
        """Instruction-style prefixes (qwen3-embedding) need a newline; .env can't hold one."""
        return v.replace("\\n", "\n")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: str | List[str]) -> List[str]:
        """Parse CORS origins from JSON string or list."""
        if isinstance(v, str):
            try:
                parsed = json.loads(v)
                if isinstance(parsed, list):
                    return parsed
            except json.JSONDecodeError:
                return [origin.strip() for origin in v.split(",")]
        return v

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir).resolve()

    @property
    def raw_data_path(self) -> Path:
        return Path(self.raw_data_dir).resolve()

    @property
    def processed_data_path(self) -> Path:
        return Path(self.processed_data_dir).resolve()

    @property
    def images_path(self) -> Path:
        return Path(self.images_dir).resolve()

    @property
    def chroma_persist_path(self) -> Path:
        return Path(self.chroma_persist_dir).resolve()


def get_settings() -> Settings:
    """Factory for Settings — cached at module level."""
    return Settings()


# Module-level singleton for convenience
settings = get_settings()

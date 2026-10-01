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
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMProviderType(str, Enum):
    """Supported LLM provider backends."""
    OLLAMA = "ollama"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"


class Settings(BaseSettings):
    """Application settings — all values read from environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- LLM Provider ---
    llm_provider: LLMProviderType = LLMProviderType.OLLAMA

    # --- Ollama ---
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_embedding_model: str = "nomic-embed-text"

    # --- OpenAI ---
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"

    # --- Anthropic ---
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-3-5-sonnet-20241022"

    # --- Neo4j ---
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "graphrag_dev_2024"

    # --- ChromaDB ---
    chroma_persist_dir: str = "./data/chroma"
    # v2: chunks embedded with nomic-embed-text's task prefixes (scripts/reembed_collection.py);
    # "graphrag_chunks" is the original, prefix-less index
    chroma_collection_name: str = "graphrag_chunks_v2"
    # nomic-embed-text is trained with task prefixes; without them relevant and
    # irrelevant chunks score almost alike. Set both to "" for models without prefixes.
    embedding_query_prefix: str = "search_query: "
    embedding_document_prefix: str = "search_document: "

    # --- Confidence Scoring ---
    confidence_threshold: float = 0.70
    max_escalations_per_sq: int = 2
    escalation_log_path: str = "./data/escalation_logs.jsonl"

    # --- Phase 3: Retrieval Quality ---
    # Enable preferred-section boosting for risk/disclosure questions
    retrieval_section_boost: bool = True
    # Preferred section for risk-factor questions
    retrieval_risk_section: str = "Item 1A Risk Factors"
    # Number of additional results fetched before reranking (overcollect ratio)
    retrieval_overcollect_k: int = 20
    # Enable CPU cross-encoder reranker (requires sentence-transformers)
    retrieval_reranker_enabled: bool = False
    # Model for cross-encoder reranking (runs on CPU, small footprint)
    retrieval_reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    # "Why / how / strategy" questions are phrased unlike filings: also search with a
    # short passage written the way a 10-K would say it (one extra LLM call)
    retrieval_query_expansion: bool = True

    # --- Phase 5: LLM Token Budget ---
    # Context window size — 4096 is safe for qwen2.5:7b at 6 GB VRAM
    ollama_num_ctx: int = 4096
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
    # Local vision-language model for chart reading (Ollama)
    vision_model: str = "qwen2.5vl:3b"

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

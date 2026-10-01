"""
Filesystem utilities — path helpers for data directories.

Ensures all data directories exist on startup and provides
typed path accessors so the rest of the codebase never
constructs raw path strings.
"""

from __future__ import annotations

from pathlib import Path

from app.config.settings import settings


def ensure_data_directories() -> None:
    """Create all required data directories if they don't exist.

    Called once at application startup.
    """
    directories = [
        settings.data_path,
        settings.raw_data_path,
        settings.processed_data_path,
        settings.images_path,
        settings.data_path / "chunks",
        settings.data_path / "metadata",
        settings.data_path / "evaluation",
        settings.chroma_persist_path,
    ]
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)


def get_document_dir(document_id: str) -> Path:
    """Get or create the directory for a specific document's processed artifacts."""
    doc_dir = settings.processed_data_path / document_id
    doc_dir.mkdir(parents=True, exist_ok=True)
    return doc_dir


def get_images_dir(document_id: str) -> Path:
    """Get or create the directory for a document's extracted images."""
    img_dir = settings.images_path / document_id
    img_dir.mkdir(parents=True, exist_ok=True)
    return img_dir


def get_chunks_dir() -> Path:
    """Get the chunks storage directory."""
    chunks_dir = settings.data_path / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    return chunks_dir


def get_metadata_dir() -> Path:
    """Get the metadata storage directory."""
    meta_dir = settings.data_path / "metadata"
    meta_dir.mkdir(parents=True, exist_ok=True)
    return meta_dir


def get_evaluation_dir() -> Path:
    """Get the evaluation data directory."""
    eval_dir = settings.data_path / "evaluation"
    eval_dir.mkdir(parents=True, exist_ok=True)
    return eval_dir


# ── Short-name aliases used by ingestion pipeline ────────────────────────────

def images_path() -> Path:
    """Path to the images directory."""
    p = settings.images_path
    p.mkdir(parents=True, exist_ok=True)
    return p


def chunks_path() -> Path:
    """Path to the chunks directory."""
    p = settings.data_path / "chunks"
    p.mkdir(parents=True, exist_ok=True)
    return p


def processed_path() -> Path:
    """Path to the processed data directory."""
    p = settings.processed_data_path
    p.mkdir(parents=True, exist_ok=True)
    return p


def metadata_path() -> Path:
    """Path to the metadata directory."""
    p = settings.data_path / "metadata"
    p.mkdir(parents=True, exist_ok=True)
    return p

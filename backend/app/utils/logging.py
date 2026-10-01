"""
Structured JSON logging — all application logs use this module.

Outputs machine-parseable JSON log lines (not print statements).
Includes request-ID tracking for tracing across async operations.
"""

from __future__ import annotations

import logging
import sys
from contextvars import ContextVar
from typing import Any

import structlog

from app.config.settings import settings

# Context variable for request-scoped trace IDs
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def set_request_id(request_id: str) -> None:
    """Set the request ID for the current async context."""
    _request_id.set(request_id)


def get_request_id() -> str | None:
    """Get the request ID for the current async context."""
    return _request_id.get()


def _add_request_id(
    logger: Any, method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Structlog processor that injects the current request ID."""
    request_id = get_request_id()
    if request_id:
        event_dict["request_id"] = request_id
    return event_dict


def _add_app_context(
    logger: Any, method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Add application-level context to every log line."""
    event_dict["app"] = "graphrag"
    return event_dict


def setup_logging() -> None:
    """Configure structured JSON logging for the entire application.

    Call once at application startup (in FastAPI lifespan).
    """
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    # Configure structlog
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            _add_app_context,
            _add_request_id,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.UnicodeDecoder(),
            structlog.processors.JSONRenderer(),
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Configure stdlib logging to route through structlog
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    # Add a single JSON handler to stdout
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)
    root_logger.addHandler(handler)

    # Quiet down noisy third-party loggers
    for noisy_logger in ("uvicorn.access", "httpx", "chromadb", "neo4j"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Get a structured logger bound to a module name.

    Usage:
        logger = get_logger(__name__)
        logger.info("ingestion_started", document_id="DOC-12", pages=47)
    """
    return structlog.get_logger(name)

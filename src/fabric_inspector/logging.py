"""Structured logging configured for MCP stdio safety."""

import logging
import sys
from collections.abc import MutableMapping
from typing import Any, cast

import structlog

from fabric_inspector.security.redaction import redact


def _redact_event(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    redacted = redact(event_dict)
    return redacted if isinstance(redacted, dict) else {"event": str(redacted)}


def configure_logging(level: str) -> None:
    """Configure JSON logs on stderr so stdout remains valid MCP transport."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        format="%(message)s",
        level=numeric_level,
        stream=sys.stderr,
        force=True,
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact_event,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger() -> structlog.stdlib.BoundLogger:
    """Return the application logger."""
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger("fabric_inspector"))

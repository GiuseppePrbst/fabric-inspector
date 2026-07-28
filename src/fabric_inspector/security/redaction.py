"""Recursive redaction for configuration, logs, and safe errors."""

import re
from collections.abc import Mapping, Sequence
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_KEY = re.compile(
    r"(?:token|password|passwd|secret|api[_-]?key|private[_-]?key|"
    r"connection[_-]?string|credential|authorization|sas(?:[_-]?token)?|"
    r"tenant[_-]?id|client[_-]?id|email)",
    re.IGNORECASE,
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_SAS_VALUE = re.compile(
    r"(?i)([?&](?:sig|se|sp|sv|spr|srt|ss)=)[^&\s]+",
)
_CONNECTION_SECRET = re.compile(
    r"(?i)\b(?:Password|Pwd|Client Secret|AccountKey)\s*=\s*[^;]+",
)
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)


def redact_text(value: str) -> str:
    """Redact common secret-bearing patterns from text."""
    value = _BEARER.sub(REDACTED, value)
    value = _JWT.sub(REDACTED, value)
    value = _SAS_VALUE.sub(lambda match: f"{match.group(1)}{REDACTED}", value)
    value = _CONNECTION_SECRET.sub(REDACTED, value)
    return _EMAIL.sub(REDACTED, value)


def redact(value: Any, *, key: str | None = None) -> Any:
    """Recursively redact sensitive keys and secret-like string values."""
    if key is not None and _SENSITIVE_KEY.search(key):
        return REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {str(item_key): redact(item, key=str(item_key)) for item_key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [redact(item) for item in value]
    return value

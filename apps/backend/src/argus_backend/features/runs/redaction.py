"""Remove credentials from anything recorded (event payloads, model requests/responses, errors)."""

import re
from typing import Any

REDACTED = "[REDACTED]"

_SECRET_KEY = re.compile(
    r"(?i)^(x-)?("
    r"authorization|proxy-authorization|cookie|set-cookie|password|passwd|secret"
    r"|client[_-]?secret|api[_-]?key|apikey|token|access[_-]?token|refresh[_-]?token"
    r"|id[_-]?token|bearer[_-]?token|session[_-]?token|private[_-]?key|credentials?"
    r")$"
)
"""Credential field names. Exact names only, so data such as token *usage counts* survives."""
_SECRET_VALUE = re.compile(
    r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"  # Authorization header values
    r"|\bargus_[A-Za-z0-9_-]{16,}"  # ARGUS principal tokens
    r"|\bsk-[A-Za-z0-9_-]{16,}"  # common provider API keys
)


def redact_text(text: str) -> str:
    return _SECRET_VALUE.sub(REDACTED, text)


def redact(value: Any) -> Any:
    """Return a copy with secret-named fields and secret-looking strings replaced."""

    if isinstance(value, dict):
        return {
            key: REDACTED if _SECRET_KEY.search(str(key)) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value

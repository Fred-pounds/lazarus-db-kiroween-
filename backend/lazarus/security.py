"""Central redaction of anything that must not leave the process: API keys, tokens, host paths.

Applied wherever text can reach a client or a log: job errors, SSE events, structured logs.
Provider SDK errors in particular may echo request URLs or headers containing the key."""
from __future__ import annotations

import re
from typing import Iterable

_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{16,}"),                                   # Google API keys
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),                                  # OpenAI-style keys
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"),
    re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|secret|password|passwd|x-goog-api-key)['\"]?\s*[=:]\s*['\"]?)[^\s'\"&,;]{6,}"),
    re.compile(r"(?i)([?&]key=)[^\s&'\"]+"),
]
_HOST_PATHS = re.compile(r"(?:/home/[^/\s\"']+|/Users/[^/\s\"']+|/root|/data/jobs|/srv/lazarus-db|/tmp/pytest-of-[^/\s\"']+)(?:/[^\s\"'\]\)]*)?")
MAX_VALUE_CHARS = 200


def redact(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Return text with keys, tokens and host paths replaced by placeholders."""
    if not isinstance(text, str) or not text:
        return text
    from lazarus.config import settings

    for secret in (*extra_secrets, getattr(settings, "ai_api_key", "")):
        if secret and len(secret) >= 8:
            text = text.replace(secret, "[REDACTED]")
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(lambda m: (m.group(1) if m.groups() else "") + "[REDACTED]", text)
    return _HOST_PATHS.sub("<path>", text)


def truncate(value: str, limit: int = MAX_VALUE_CHARS) -> str:
    """Long free-text values (user source, model output) are never logged verbatim."""
    return value if len(value) <= limit else "[REDACTED: %d chars]" % len(value)

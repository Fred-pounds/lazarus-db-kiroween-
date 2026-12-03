"""Structured JSON logging (LDB-103).

One JSON object per line. Stage transitions carry job_id, stage, event_type and duration_ms.
Every string passes through redaction (keys, tokens, host paths) and values longer than
200 characters are replaced by a size marker, so user source and model output never reach logs."""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from typing import Any

from lazarus.security import MAX_VALUE_CHARS, redact, truncate

# Attributes every LogRecord has; anything else was passed via `extra=` and is logged as a field.
_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime", "taskName"}
_STAGE_FIELDS = ("job_id", "stage", "event_type", "duration_ms", "error_code")


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return truncate(redact(value))
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in list(value.items())[:50]}
    if isinstance(value, (list, tuple, set)):
        return [_clean(v) for v in list(value)[:50]]
    return truncate(redact(repr(value)))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": _clean(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                entry[key] = _clean(value)
        if record.exc_info and record.exc_info[0] is not None:
            # Class name and a redacted, truncated message. Frames (which hold host paths and code) stay out of logs.
            entry["error_type"] = record.exc_info[0].__name__
            entry["error"] = _clean(str(record.exc_info[1]))
        return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))


def configure_logging() -> None:
    """Install the JSON handler on the root logger and route structlog through it."""
    level = os.environ.get("LAZARUS_LOG_LEVEL", "INFO").upper()
    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, "_lazarus", False)]:
        root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stderr)
    handler._lazarus = True                                             # type: ignore[attr-defined]
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level)
    try:
        import structlog
        structlog.configure(
            processors=[structlog.processors.format_exc_info,
                        structlog.stdlib.render_to_log_kwargs],
            logger_factory=structlog.stdlib.LoggerFactory(), wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=False)
    except ImportError:
        pass

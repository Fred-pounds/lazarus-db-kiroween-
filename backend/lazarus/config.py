"""Application configuration loaded from environment variables."""

import os
from pathlib import Path


def _int(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, str(default)))
    except (TypeError, ValueError):
        return default


def load_env_file(path: Path) -> list[str]:
    """Load KEY=VALUE lines into os.environ without overriding variables already set.

    Returns the names loaded (never the values). Supports comments, blank lines,
    an optional leading `export`, and single or double quotes."""
    loaded: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def _load_dotenv() -> None:
    if os.environ.get("LAZARUS_DISABLE_DOTENV") == "1":
        return
    here = Path(__file__).resolve()
    for candidate in (here.parents[2] / ".env", here.parents[1] / ".env"):   # repo root, then backend/
        if candidate.is_file():
            load_env_file(candidate)


_load_dotenv()


class Settings:
    """All runtime configuration for Lazarus DB."""

    # AI provider
    ai_provider: str
    ai_model: str
    ai_api_key: str
    ai_max_rpm: int

    # Execution mode: "live" | "demo" | "replay"
    demo_mode: str

    # Persistence
    database_url: str
    jobs_root: str

    # Upload limits
    max_upload_mb: int
    max_upload_files: int

    # Repair
    repair_max_attempts: int

    # Verification budgets
    verify_quick_examples: int
    verify_deep_examples: int
    verify_deep_budget_s: int

    def __init__(self) -> None:
        self.ai_provider = os.getenv("LAZARUS_AI_PROVIDER", "gemini")
        self.ai_model = os.getenv("LAZARUS_AI_MODEL", "")
        self.ai_api_key = os.getenv("LAZARUS_AI_API_KEY", "")
        self.ai_max_rpm = _int("LAZARUS_AI_MAX_RPM", 0)
        self.demo_mode = os.getenv("LAZARUS_DEMO_MODE", "live")
        self.database_url = os.getenv("DATABASE_URL", "")
        self.jobs_root = os.getenv("JOBS_ROOT", "/tmp/lazarus-dev")
        self.max_upload_mb = _int("MAX_UPLOAD_MB", 50)
        self.max_upload_files = _int("MAX_UPLOAD_FILES", 2000)
        self.repair_max_attempts = _int("REPAIR_MAX_ATTEMPTS", 3)
        self.verify_quick_examples = _int("VERIFY_QUICK_EXAMPLES", 100)
        self.verify_deep_examples = _int("VERIFY_DEEP_EXAMPLES", 1000)
        self.verify_deep_budget_s = _int("VERIFY_DEEP_BUDGET_S", 300)


settings = Settings()

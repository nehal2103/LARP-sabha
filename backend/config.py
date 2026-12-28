"""Environment configuration, mock-mode detection, and secret redaction."""

from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT_DIR / ".env"

PASS_THRESHOLD = 0.67
MAX_TASK_RETRIES = 3
MAX_QUIZ_REGEN = 2
MEMORY_CHECK_GAPS = (2, 4, 8)  # days until the next check after each pass in a row

# Scheduled research digests
DIGEST_RETRY_DELAYS = (5, 30, 120)  # seconds to wait before each further attempt
DIGEST_DEADLINE_SECONDS = 60 * 60  # a run is on time if it finishes this soon after its slot
DIGEST_CATCH_UP_AFTER_SECONDS = 5 * 60  # starting later than this is labelled a catch-up run
DIGEST_OVERLAP_DAYS = 3  # papers are often indexed a few days after publication
DIGEST_MAX_WINDOW_DAYS = 60
DIGEST_SEARCH_LIMIT = 12  # candidates per paper source
DIGEST_MIN_RELEVANCE = 0.5


def load_env(path: Path | None = None) -> None:
    """Load simple KEY=VALUE pairs from .env without overriding existing env vars."""
    env_file = path or ENV_PATH
    if not env_file.is_file():
        return
    with env_file.open("r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key:
                os.environ.setdefault(key, value)


load_env()


def get_llm_config() -> dict[str, str | float]:
    """Return current LLM configuration from environment."""
    timeout_raw = os.getenv("LLM_TIMEOUT_SECONDS", "60").strip()
    try:
        timeout = max(1.0, float(timeout_raw))
    except ValueError:
        timeout = 60.0
    return {
        "base_url": os.getenv("LLM_BASE_URL", "").strip(),
        "api_key": os.getenv("LLM_API_KEY", "").strip(),
        "model": os.getenv("LLM_MODEL", "").strip(),
        "timeout": timeout,
    }


def is_mock_mode() -> bool:
    """Mock mode is active when no LLM_API_KEY is configured."""
    return not os.getenv("LLM_API_KEY", "").strip()


def search_setting() -> str:
    """Return SEARCH_PROVIDER as written: "auto", "mock" or "openalex_arxiv"."""
    return os.getenv("SEARCH_PROVIDER", "").strip().lower() or "auto"


def search_provider() -> str:
    """Return configured source search provider."""
    provider = search_setting()
    if provider == "auto":
        return "mock" if is_mock_mode() else "openalex_arxiv"
    return provider


def redact_secrets(text: str) -> str:
    """Scrub configured API keys from logs or error messages."""
    if not text:
        return text
    cleaned = str(text)
    for var in ("LLM_API_KEY",):
        secret = os.getenv(var, "").strip()
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned

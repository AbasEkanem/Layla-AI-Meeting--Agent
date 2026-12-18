"""Load .env into os.environ before any credential or config module reads it.

LAYLA.py, memory_config.py, and every subagent's tools resolve os.getenv at
import time, so load_env() must run first. Thin wrapper over python-dotenv that
reports which gating keys are PRESENT (never their values) so a misconfigured run
fails loud and early instead of deep inside a tool call.
"""

from __future__ import annotations

import logging
import os

from dotenv import find_dotenv, load_dotenv

_log = logging.getLogger("layla.env")

# Credentials with no safe default — absent means the matching integration can
# only return "not configured" at call time. Keys that have working defaults at
# their call site (GOOGLE_OAUTH_TOKEN, ATTENDEE_API_BASE, DEEPGRAM_MODEL,
# JIRA_DEFAULT_PROJECT, the CALENDAR_* knobs) are intentionally omitted.
_GATING_KEYS = (
    "COMETAPI_API_KEY",    # primary model provider (gpt-6-luna via CometAPI)
    "GOOGLE_API_KEY",      # optional fallback: google_genai models
    "GROQ_API_KEY",        # optional fallback: groq/<model> ids
    "NVIDIA_API_KEY",         # model provider when LAYLA_MODEL=nvidia:<id>
    "TAVILY_API_KEY",         # chat web_search tool (optional; else reports unavailable)
    "DEEPGRAM_API_KEY",       # capture transcription
    "ATTENDEE_API_KEY",       # capture meeting bot
    "JIRA_URL", "JIRA_EMAIL", "JIRA_API_TOKEN",   # Milo
    "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD",        # Dex SMTP fallback
    "SLACK_BOT_TOKEN",        # Vera
    "POSTGRES_CONN_STRING",   # checkpointer + store (else in-memory fallback)
)


def load_env(*, override: bool = False) -> dict[str, bool]:
    """Populate os.environ from the nearest .env; return {key: is_set} for the
    gating keys. Values are never returned or logged."""
    try:
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
        os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    except ImportError:
        pass
    path = find_dotenv(usecwd=True)
    if path:
        load_dotenv(path, override=override)
        _log.info("loaded environment from %s", path)
    else:
        _log.warning("no .env found; relying on the process environment")
    present = {k: bool(os.getenv(k)) for k in _GATING_KEYS}
    missing = [k for k, ok in present.items() if not ok]
    if missing:
        _log.warning("unset (those integrations will report 'not configured'): %s",
                     ", ".join(missing))
    return present


def require_env(*keys: str) -> None:
    """Raise RuntimeError if any of `keys` is unset — for fail-fast entrypoints."""
    missing = [k for k in keys if not os.getenv(k)]
    if missing:
        raise RuntimeError(
            f"required environment variable(s) not set: {', '.join(missing)}"
        )

"""Where the server reads its settings and keeps its local data.

Settings come from environment variables. Missing ones are filled from the
first .env file found, in this order:

1. the path in FRESHDESK_ENV_FILE
2. ~/.config/freshdesk-mcp/.env  (recommended for team installs)
3. <repo root>/.env              (for running from a local checkout)
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
USER_CONFIG_DIR = Path.home() / ".config" / "freshdesk-mcp"


def load_settings() -> Path | None:
    """Load the first .env found (without overriding real env vars). Returns its path."""
    candidates = []
    if os.environ.get("FRESHDESK_ENV_FILE"):
        candidates.append(Path(os.environ["FRESHDESK_ENV_FILE"]).expanduser())
    candidates += [USER_CONFIG_DIR / ".env", REPO_ROOT / ".env"]
    for path in candidates:
        if path.is_file():
            load_dotenv(path, override=False)
            return path
    return None


def _env(name: str) -> str | None:
    return (os.environ.get(name) or "").strip() or None


def _env_list(name: str) -> list[str]:
    return [part.strip() for part in (os.environ.get(name) or "").split(",") if part.strip()]


def assignee_field() -> str | None:
    """Custom field that records who owns a ticket (e.g. "cf_assigned_to"), for helpdesks
    where tickets are routed to a shared agent. Unset: ownership is Freshdesk's own agent."""
    return _env("FRESHDESK_ASSIGNEE_FIELD")


def assignee_name() -> str | None:
    """The user's value in the assignee_field dropdown, exactly as it appears there."""
    return _env("FRESHDESK_DEFAULT_ASSIGNEE_NAME")


def signature_name() -> str | None:
    """Name to sign replies with: FRESHDESK_SIGNATURE_NAME, else the assignee's first name."""
    explicit = _env("FRESHDESK_SIGNATURE_NAME")
    if explicit:
        return explicit
    name = assignee_name()
    return name.split()[0] if name else None


def pattern_fields() -> dict[str, list[str]]:
    """Custom fields recorded as category / product / issue on each resolution pattern.
    Each setting is a comma-separated list; the first non-empty field wins."""
    return {
        "category": _env_list("FRESHDESK_CATEGORY_FIELD"),
        "product": _env_list("FRESHDESK_PRODUCT_FIELD"),
        "issue": _env_list("FRESHDESK_ISSUE_FIELD"),
    }


def playbook_dir() -> Path:
    """Folder for the local resolution-patterns file. It holds ticket content, so it
    lives outside the repo by default and is never committed."""
    explicit = os.environ.get("FRESHDESK_PLAYBOOK_DIR")
    if explicit:
        return Path(explicit).expanduser()
    return Path.home() / ".local" / "share" / "freshdesk-mcp"


def require_rca() -> bool:
    """FRESHDESK_REQUIRE_RCA=true: refuse to resolve or close a ticket that has no RCA note."""
    return (_env("FRESHDESK_REQUIRE_RCA") or "").lower() in ("1", "true", "yes", "on")


def rca_markers() -> list[str]:
    """Phrases that mark a private note as an RCA (case-insensitive, any one is enough).
    FRESHDESK_RCA_MARKERS as a comma list; default "root cause"."""
    return [m.lower() for m in _env_list("FRESHDESK_RCA_MARKERS")] or ["root cause"]

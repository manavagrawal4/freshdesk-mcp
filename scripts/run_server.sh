#!/usr/bin/env bash
# Start the Freshdesk MCP server from a private venv, creating or refreshing it when the
# plugin is installed or updated. Needs python3 >= 3.10 on PATH. Logs go to stderr only:
# stdout is the MCP channel.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="${FRESHDESK_VENV_DIR:-$HOME/.local/share/freshdesk-mcp/venv}"
STAMP="$VENV/.installed-from"

if [ ! -x "$VENV/bin/freshdesk-mcp" ] || [ "$(cat "$STAMP" 2>/dev/null)" != "$ROOT" ]; then
  PY="$(command -v python3 || true)"
  if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    echo "freshdesk-mcp: python3 >= 3.10 is required on PATH" >&2
    exit 1
  fi
  echo "freshdesk-mcp: installing into $VENV" >&2
  "$PY" -m venv "$VENV" >&2
  "$VENV/bin/pip" install --quiet --disable-pip-version-check "$ROOT" >&2
  echo "$ROOT" > "$STAMP"
fi

exec "$VENV/bin/freshdesk-mcp"

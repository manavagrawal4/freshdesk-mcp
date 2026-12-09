#!/usr/bin/env bash
# Run the read-only daily triage (skills/daily-triage) with Claude Code and save the digest.
#
# Claude can only read: Freshdesk read tools, Read/Grep/Glob, skills, and any extra read-only
# tools you list. Anything that writes (replies, notes, status, fields, Bash, Edit, Write) is
# denied, and nothing outside the allow list can run because no one is there to approve it.
#
# Settings (environment, or ~/.config/freshdesk-mcp/triage.env):
#   TRIAGE_WORKDIR            Folder Claude runs in, e.g. your code repo (default: $HOME)
#   TRIAGE_ADD_DIRS           Extra folders it may read, space-separated (e.g. your org playbook)
#   TRIAGE_EXTRA_PROMPT_FILE  Org-specific instructions appended to the prompt
#   TRIAGE_EXTRA_TOOLS        Extra read-only tools to allow, space-separated
#                             (e.g. "mcp__my-logs__query mcp__sentry__search_issues")
#   TRIAGE_BUDGET_USD         Spend cap per run (default 5)
#   TRIAGE_MODEL              Model alias, optional
#   TRIAGE_OUT_DIR            Where digests go (default ~/.local/share/freshdesk-mcp/triage)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONF="${FRESHDESK_TRIAGE_ENV:-$HOME/.config/freshdesk-mcp/triage.env}"
# shellcheck disable=SC1090
[[ -f "$CONF" ]] && set -a && source "$CONF" && set +a

WORKDIR="${TRIAGE_WORKDIR:-$HOME}"
OUT_DIR="${TRIAGE_OUT_DIR:-$HOME/.local/share/freshdesk-mcp/triage}"
BUDGET="${TRIAGE_BUDGET_USD:-5}"
CLAUDE_BIN="${CLAUDE_BIN:-$(command -v claude || echo "$HOME/.local/bin/claude")}"
mkdir -p "$OUT_DIR/logs"

READ_TOOLS="whoami list_tickets search_tickets get_ticket list_statuses list_ticket_fields
validate_ticket_fields check_sla_status find_resolution_patterns"
WRITE_TOOLS="reply_to_ticket add_internal_note update_ticket_status set_custom_fields"
allowed=(Read Grep Glob Skill)
denied=(Bash Edit Write NotebookEdit WebFetch WebSearch Agent)
# The server's tools are named differently when installed directly vs as a plugin.
for prefix in mcp__freshdesk__ mcp__plugin_freshdesk_freshdesk__; do
  for t in $READ_TOOLS; do allowed+=("$prefix$t"); done
  for t in $WRITE_TOOLS; do denied+=("$prefix$t"); done
done
# shellcheck disable=SC2206
allowed+=(${TRIAGE_EXTRA_TOOLS:-})

add_dirs=()
for d in ${TRIAGE_ADD_DIRS:-}; do add_dirs+=(--add-dir "$d"); done

last_run="$(cat "$OUT_DIR/.last_run" 2>/dev/null || true)"
now_iso="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
prompt="$(awk 'f>=2{print} /^---$/{f++}' "$ROOT/skills/daily-triage/SKILL.md")"
prompt+=$'\n\n'"Now: $now_iso. Last run: ${last_run:-unknown}."
if [[ -n "${TRIAGE_EXTRA_PROMPT_FILE:-}" ]]; then
  prompt+=$'\n\n## Organization instructions\n\n'"$(cat "$TRIAGE_EXTRA_PROMPT_FILE")"
fi

stamp="$(date +%Y-%m-%d-%H%M)"
tmp="$OUT_DIR/.digest-$stamp.tmp"
log="$OUT_DIR/logs/$stamp.log"
model_args=()
[[ -n "${TRIAGE_MODEL:-}" ]] && model_args=(--model "$TRIAGE_MODEL")

notify() {
  command -v osascript >/dev/null && osascript -e "display notification \"$1\" with title \"Freshdesk triage\"" || true
}

cd "$WORKDIR"
if "$CLAUDE_BIN" -p "$prompt" \
    --permission-mode dontAsk \
    --allowedTools "${allowed[@]}" \
    --disallowedTools "${denied[@]}" \
    --max-budget-usd "$BUDGET" \
    --no-session-persistence \
    --output-format text \
    ${add_dirs[@]+"${add_dirs[@]}"} ${model_args[@]+"${model_args[@]}"} \
    >"$tmp" 2>"$log" && [[ -s "$tmp" ]]; then
  out="$OUT_DIR/$stamp.md"
  mv "$tmp" "$out"
  ln -sf "$out" "$OUT_DIR/latest.md"
  echo "$now_iso" >"$OUT_DIR/.last_run"
  summary="$(grep -m1 -iE 'need work|needs work' "$out" | head -c 120 || true)"
  notify "${summary:-Digest ready}"
  echo "$out"
else
  rm -f "$tmp"
  notify "Run failed, see $log"
  echo "Triage failed; log: $log" >&2
  exit 1
fi

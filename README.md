# freshdesk-mcp

Work Freshdesk tickets from Claude Code (or any MCP client): read a ticket and its whole thread,
investigate, post internal notes, draft and send replies with attachments, set any status
including your custom ones, and reuse how similar tickets were solved before.

It is safe by default. **Customer replies are always previewed and only sent after you say
"send it"**, and the rules that keep it that way ship with the server and the plugin.

## Install as a Claude Code plugin

Needs Claude Code and `python3` 3.10+ on your PATH.

```
/plugin marketplace add manavagrawal4/freshdesk-mcp
/plugin install freshdesk@freshdesk-mcp
```

The install asks for your Freshdesk domain and API key (Freshdesk → your avatar → Profile settings
→ View API key; it is stored in your OS keychain), plus optional settings (see
[Configuration](#configuration)). Change them later with `/plugin configure freshdesk@freshdesk-mcp`.

Run `/reload-plugins`, then check `/mcp` shows `plugin:freshdesk:freshdesk` as connected. The first
start builds a private Python environment (about 20 seconds).

Update with `/plugin marketplace update freshdesk-mcp`.

## What you can ask

- "Check ticket 12345" or paste a ticket link: reads it, investigates, reports back with a draft.
- "Add a detailed internal note with what we found."
- "Draft a reply" → review → "send it".
- "Attach the CSV I just generated" / "forward the screenshot from ticket 12340".
- "Mark it as waiting on customer response."
- "Resolve it: refund was processed on 3 Dec" (saves a resolution pattern).
- `/freshdesk:triage-tickets`: summarizes your open tickets and drafts replies, read-only.
- "How have we solved 'payment not reflecting' before?"
- "Learn from how we've worked our tickets": proposes rule and playbook updates from your history.

## Tools

| Tool | What it does |
|---|---|
| `whoami` | Domain, API-key agent, how "me" is resolved, signature, pattern settings |
| `list_tickets` | Your tickets by default (`assigned_to="me"`); filter by any status name |
| `search_tickets` | Freshdesk query syntax, e.g. `status:2 AND priority:>2` |
| `get_ticket` | Ticket, full thread, CC/BCC, attachments with download links |
| `reply_to_ticket` | Preview with `confirm=False`, send with `confirm=True` plus the preview's `preview_token` (the server refuses a send whose content differs from the preview). Keeps existing CC/BCC. Attach local files (`attachments`) or forward files by URL (`attachment_urls`); 20 MB total |
| `add_internal_note` | Private note, same attachment options |
| `update_ticket_status` | Any status on the account by name or code, e.g. `Waiting on Customer Response`; priority; records a resolution pattern when resolving; optionally refuses to resolve without an RCA note |
| `list_statuses` | All statuses, including custom ones |
| `set_custom_fields` | Set custom fields by internal name |
| `validate_ticket_fields` | Required fields still missing before close |
| `list_ticket_fields` | Field config and dropdown values |
| `check_sla_status` | Tickets past their response or resolution SLA |
| `find_resolution_patterns` | How similar tickets were resolved before |

## Skills and agent (plugin)

| Name | Use |
|---|---|
| `freshdesk-rules` | Draft-first replies, internal notes, HTML formatting, signatures, statuses, attachments, privacy. Loaded before any write. |
| `handle-ticket` | One ticket end to end: read → precedent → investigate → report → note → reply → status |
| `triage-tickets` | Runs the `freshdesk-triage` agent over your open tickets |
| `learn-from-history` | Reads your past Claude Code sessions (locally), finds recurring ticket types, fixes and the corrections you made, and proposes rule and skill updates |
| `freshdesk-triage` agent | Read-only: can investigate and draft, can't send or change anything |

A short version of the rules is also sent as MCP server instructions, so they apply in any client.

## Configuration

| Plugin setting | Env var | Meaning |
|---|---|---|
| Freshdesk domain | `FRESHDESK_DOMAIN` | e.g. `yourcompany.freshdesk.com` (required) |
| Freshdesk API key | `FRESHDESK_API_KEY` | required |
| Reply signature name | `FRESHDESK_SIGNATURE_NAME` | Defaults to your first name |
| Assignee custom field | `FRESHDESK_ASSIGNEE_FIELD` | See below |
| Your assignee name | `FRESHDESK_DEFAULT_ASSIGNEE_NAME` | See below |
| Category / product / issue field | `FRESHDESK_CATEGORY_FIELD`, `FRESHDESK_PRODUCT_FIELD`, `FRESHDESK_ISSUE_FIELD` | Custom fields recorded on each resolution pattern. Comma-separated fallbacks allowed. Default category: the ticket Type |
| Require an RCA note | `FRESHDESK_REQUIRE_RCA` | `true`: resolving/closing fails until the ticket has a private note containing a marker |
| RCA note markers | `FRESHDESK_RCA_MARKERS` | Comma-separated, case-insensitive; default `root cause` |
| | `FRESHDESK_PLAYBOOK_DIR` | Where the patterns file lives (default `~/.local/share/freshdesk-mcp`) |

**Who is "me"?** By default, tickets assigned (in Freshdesk) to the agent that owns the API key.
Some helpdesks route every ticket to one shared agent and keep the real owner in a custom
dropdown. For those, set the assignee field (e.g. `cf_assigned_to`) and your exact value in it.
`assigned_to` then also accepts anyone's name from that dropdown.

## Resolution patterns

`find_resolution_patterns` reads a local JSONL file. Each ticket resolved through
`update_ticket_status` with a `resolution_summary` adds a line. It holds ticket content, so it
stays on your machine and is never committed. To seed it from past resolved tickets (re-runnable):

```bash
<venv>/bin/python scripts/bootstrap_patterns.py
```

## Learning from your own history

`scripts/mine_claude_history.py` (standard library only) reads your Claude Code transcripts and
writes a per-ticket digest to `~/.local/share/freshdesk-mcp/history-digest.md`: what was asked,
tools used, corrections, and what was sent and resolved. The `learn-from-history` skill turns it
into proposed rule and skill changes. The digest holds customer data and stays on your machine.

Claude Code deletes transcripts after 30 days by default; raise `cleanupPeriodDays` in
`~/.claude/settings.json` to learn from more history.

## Morning triage on a schedule (macOS)

`scripts/daily_triage.sh` runs the `daily-triage` skill with `claude -p` and saves a digest of your
open tickets: what's new, what was checked, the likely cause, a draft reply and a draft RCA for
each. It can only read. Write tools, Bash, Edit and Write are denied, and nothing outside the
allow list can run, so every reply and note still goes through you.

```bash
scripts/schedule_daily_triage.sh install 09:30   # weekdays, via launchd
scripts/schedule_daily_triage.sh run             # once, now
open ~/.local/share/freshdesk-mcp/triage/latest.md
```

If the run needs files in `~/Documents`, `~/Desktop` or `~/Downloads` (a code repo, a playbook),
macOS blocks scheduled jobs from reading them: add `/bin/bash` under System Settings → Privacy &
Security → Full Disk Access. Otherwise the log shows `Operation not permitted`.

Settings live in `~/.config/freshdesk-mcp/triage.env` (see the top of `daily_triage.sh`): the folder
to run in (e.g. your code repo), extra read-only tools such as a log search, an org prompt file
and a spend cap (`TRIAGE_BUDGET_USD`, default 5).

## Without the plugin

```bash
git clone https://github.com/manavagrawal4/freshdesk-mcp && cd freshdesk-mcp
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
mkdir -p ~/.config/freshdesk-mcp && cp .env.example ~/.config/freshdesk-mcp/.env   # then edit it
claude mcp add freshdesk -s user -- "$PWD/.venv/bin/freshdesk-mcp"
```

Settings come from environment variables, then the first `.env` at `$FRESHDESK_ENV_FILE`,
`~/.config/freshdesk-mcp/.env`, or the repo root. Without the plugin, copy `skills/*` to
`~/.claude/skills/` and `agents/*` to `~/.claude/agents/`, and change the agent's tool prefix
from `mcp__plugin_freshdesk_freshdesk__` to `mcp__freshdesk__`.

## Customizing for your organization

Keep this plugin generic and add an org plugin next to it with your own marketplace:

- a marketplace that lists this plugin (pinned to a tag) and your org plugin;
- org skills: what your ticket types mean, which status to use when, your IDs and systems, tone;
- a one-line setup that fills this plugin's settings with your field names:
  `echo '{"assignee_field":"cf_owner", ...}' | claude plugin configure freshdesk@<marketplace> --values-stdin`.

## Contributing

- `.venv/bin/pytest` and `claude plugin validate ./` before a PR.
- Learned a rule the hard way? Add it to `skills/freshdesk-rules/SKILL.md`, and to
  `SERVER_INSTRUCTIONS` in `server.py` if it's critical.
- Bump `version` in `pyproject.toml` and `.claude-plugin/plugin.json` together.
- Never commit `.env`, API keys or ticket content.

## License

MIT

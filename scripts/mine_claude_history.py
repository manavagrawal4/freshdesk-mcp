#!/usr/bin/env python3
"""Summarize how Freshdesk tickets were worked in your Claude Code sessions.

Reads Claude Code transcripts (~/.claude/projects/**/*.jsonl), finds sessions that used this
server's tools, and writes one Markdown section per ticket: what the user asked, which tools were
used, what the user corrected, and what was finally sent, noted, set and resolved.

The output contains ticket and customer content. It is written to your machine only (default
~/.local/share/freshdesk-mcp/history-digest.md) and is meant to be read by you or your assistant to
improve rules and skills — never commit or share it as is.

Usage:
    python3 mine_claude_history.py [--days 90] [--projects-dir ~/.claude/projects] [--out FILE]

Standard library only, so it runs with any python3 >= 3.10.
"""

from __future__ import annotations

import argparse
import collections
import html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Tool names for this server, installed directly (mcp__freshdesk__) or as a plugin.
TOOL_PREFIXES = ("mcp__freshdesk__", "mcp__plugin_freshdesk_freshdesk__")
TICKET_URL_RE = re.compile(r"/(?:a/)?tickets/(\d+)")
# User turns that push back on the assistant's work; worth reading as candidate rules.
CORRECTION_RE = re.compile(
    r"\b(no|not|don'?t|do not|never|wrong|instead|shouldn'?t|why did|remove|incorrect|isn'?t)\b",
    re.IGNORECASE,
)


def _strip(text: str | None, limit: int) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _tool_short_name(name: str) -> str | None:
    for prefix in TOOL_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix):]
    return None


def _user_text(message: dict) -> str | None:
    content = message.get("content")
    if isinstance(content, str):
        return content
    return None  # tool results and other structured turns


def _is_noise(text: str) -> bool:
    return text.startswith("<") or text.startswith("This session is being continued")


def _looks_pasted(text: str) -> bool:
    """Shell output, tracebacks, file paths or long pastes: data the user shared, not feedback."""
    stripped = text.lstrip()
    return (
        len(text) > 600
        or stripped.startswith(("In [", "/", "~/", "http", "Traceback", "$ ", ">>>"))
        or "Traceback (most recent call last)" in text
        or text.count("\n") > 8
    )


def _new_ticket() -> dict:
    return {
        "sessions": set(),
        "first": None,
        "last": None,
        "asks": [],
        "corrections": [],
        "tools": collections.Counter(),
        "sent": [],
        "notes": [],
        "status": [],
        "fields": [],
    }


def mine(projects_dir: Path, since: datetime) -> dict[int, dict]:
    tickets: dict[int, dict] = collections.defaultdict(_new_ticket)
    for path in projects_dir.rglob("*.jsonl"):
        if "subagents" in path.parts:
            continue
        if datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < since:
            continue
        current: int | None = None
        last_assistant_sent_draft = False
        with path.open(errors="ignore") as f:
            for line in f:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                message = record.get("message") or {}
                ts = (record.get("timestamp") or "")[:10] or None

                if record.get("type") == "user":
                    text = _user_text(message)
                    if not text or _is_noise(text):
                        continue
                    ids = TICKET_URL_RE.findall(text)
                    if ids:
                        current = int(ids[-1])
                    if current is None:
                        continue
                    t = tickets[current]
                    t["asks"].append(_strip(text, 200))
                    if last_assistant_sent_draft and CORRECTION_RE.search(text) and not _looks_pasted(text):
                        t["corrections"].append(_strip(text, 300))
                    continue

                if record.get("type") != "assistant":
                    continue
                last_assistant_sent_draft = False
                for block in message.get("content") or []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and current is not None:
                        last_assistant_sent_draft = True
                    if block.get("type") != "tool_use":
                        continue
                    name = block.get("name", "")
                    inp = block.get("input") or {}
                    short = _tool_short_name(name)
                    if short and inp.get("ticket_id"):
                        current = int(inp["ticket_id"])
                    if current is None:
                        continue
                    t = tickets[current]
                    t["sessions"].add(path.stem)
                    if ts:
                        t["first"] = min(filter(None, [t["first"], ts]))
                        t["last"] = max(filter(None, [t["last"], ts]))
                    if name.startswith("mcp__") and not short:
                        label = name.split("__")[1]  # another MCP server, e.g. a log search
                    else:
                        label = short or name
                    t["tools"][label] += 1
                    if short == "reply_to_ticket" and inp.get("confirm"):
                        t["sent"].append(_strip(inp.get("body"), 1200))
                    elif short == "add_internal_note":
                        t["notes"].append(_strip(inp.get("body"), 1200))
                    elif short == "update_ticket_status":
                        t["status"].append({k: v for k, v in inp.items() if k != "ticket_id"})
                    elif short == "set_custom_fields":
                        t["fields"].append(inp.get("custom_fields"))
    return {k: v for k, v in tickets.items() if v["sessions"]}


def render(tickets: dict[int, dict], days: int) -> str:
    lines = [
        "# Freshdesk work in Claude Code sessions",
        "",
        f"Last {days} days, {len(tickets)} tickets. Contains customer data: keep local.",
        "",
    ]
    for tid, t in sorted(tickets.items(), key=lambda kv: kv[1]["first"] or ""):
        lines += [f"## Ticket {tid}  ({t['first']} → {t['last']}, {len(t['sessions'])} session(s))", ""]
        lines.append("**Tools:** " + ", ".join(f"{k} ×{v}" for k, v in t["tools"].most_common(12)))
        if t["asks"]:
            lines += ["", "**User asked:**"] + [f"- {a}" for a in t["asks"][:12]]
        if t["corrections"]:
            lines += ["", "**User corrected:**"] + [f"- {c}" for c in t["corrections"]]
        if t["fields"]:
            lines += ["", f"**Fields set:** `{json.dumps(t['fields'][-1])}`"]
        for status in t["status"][-1:]:
            lines += ["", f"**Final status:** {status.get('status')}"]
            if status.get("resolution_summary"):
                lines.append(f"**Resolution:** {status['resolution_summary']}")
        if t["notes"]:
            lines += ["", f"**Internal note:** {t['notes'][-1]}"]
        if t["sent"]:
            lines += ["", f"**Reply sent:** {t['sent'][-1]}"]
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--projects-dir", default="~/.claude/projects")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    playbook_dir = Path(os.environ.get("FRESHDESK_PLAYBOOK_DIR") or "~/.local/share/freshdesk-mcp")
    out = Path(args.out or playbook_dir / "history-digest.md").expanduser()
    since = datetime.now(timezone.utc) - timedelta(days=args.days)

    tickets = mine(Path(args.projects_dir).expanduser(), since)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(tickets, args.days))
    print(f"{len(tickets)} tickets → {out}")


if __name__ == "__main__":
    main()

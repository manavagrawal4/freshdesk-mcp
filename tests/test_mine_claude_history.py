import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "mine_claude_history", Path(__file__).resolve().parents[1] / "scripts" / "mine_claude_history.py"
)
miner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(miner)

P = "mcp__plugin_freshdesk_freshdesk__"


def user(text):
    return {"type": "user", "timestamp": "2026-12-01T10:00:00Z", "message": {"content": text}}


def assistant(*blocks):
    return {"type": "assistant", "timestamp": "2026-12-01T10:01:00Z", "message": {"content": list(blocks)}}


def tool(name, **inp):
    return {"type": "tool_use", "name": name, "input": inp}


def text(t):
    return {"type": "text", "text": t}


def write_session(tmp_path, records, sub="proj"):
    d = tmp_path / sub
    d.mkdir(parents=True, exist_ok=True)
    f = d / "s1.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in records))
    return tmp_path


def test_mines_ticket_workflow(tmp_path):
    root = write_session(tmp_path, [
        user("https://x.freshdesk.com/a/tickets/555 check this"),
        assistant(tool(P + "get_ticket", ticket_id=555), tool("mcp__coralogix-server__query_dataprime", query="q")),
        assistant(text("Here is the draft: <p>Hi</p>")),
        user("don't mention the vendor name"),
        assistant(tool(P + "reply_to_ticket", ticket_id=555, body="<p>Hi there</p>", confirm=False)),
        user("send it"),
        assistant(tool(P + "reply_to_ticket", ticket_id=555, body="<p>Hi there</p>", confirm=True)),
        assistant(tool(P + "set_custom_fields", ticket_id=555, custom_fields={"cf_x": "y"})),
        assistant(tool(P + "update_ticket_status", ticket_id=555, status="resolved", resolution_summary="fixed X")),
    ])
    tickets = miner.mine(root, datetime.now(timezone.utc) - timedelta(days=1))
    t = tickets[555]
    assert t["tools"]["get_ticket"] == 1 and t["tools"]["coralogix-server"] == 1
    assert t["corrections"] == ["don't mention the vendor name"]
    assert t["sent"] == ["Hi there"]
    assert t["fields"] == [{"cf_x": "y"}]
    assert t["status"][-1]["resolution_summary"] == "fixed X"

    md = miner.render(tickets, 1)
    assert "## Ticket 555" in md and "**Resolution:** fixed X" in md and "**Reply sent:** Hi there" in md


def test_ignores_subagents_and_sessions_without_tools(tmp_path):
    write_session(tmp_path, [user("tickets/1 hello")], sub="proj")
    write_session(tmp_path, [assistant(tool(P + "get_ticket", ticket_id=2))], sub="proj/x/subagents")
    assert miner.mine(tmp_path, datetime.now(timezone.utc) - timedelta(days=1)) == {}


def test_direct_install_prefix(tmp_path):
    write_session(tmp_path, [assistant(tool("mcp__freshdesk__get_ticket", ticket_id=7))])
    assert miner.mine(tmp_path, datetime.now(timezone.utc) - timedelta(days=1))[7]["tools"]["get_ticket"] == 1

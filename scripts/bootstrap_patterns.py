"""One-off (re-runnable) script: mine resolved/closed tickets to seed
the local patterns.jsonl (see config.playbook_dir) with historical resolution patterns.

For each resolved/closed ticket, the Category/Product/Query Type custom
fields are pulled, and the last public reply is used as a rough
resolution_summary (there's no human-written summary for old tickets, so
this is a stand-in until better summaries accumulate from live usage via
update_ticket_status).

Already-seen ticket ids (source="historical") are skipped on re-run, so this
can be safely run again later to pick up newly resolved tickets.

Usage: .venv/bin/python scripts/bootstrap_patterns.py [--limit N]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from freshdesk_mcp.config import load_settings  # noqa: E402

load_settings()

from freshdesk_mcp import playbook  # noqa: E402
from freshdesk_mcp.freshdesk_client import FreshdeskClient  # noqa: E402
from freshdesk_mcp.text_utils import strip_html  # noqa: E402

MAX_PAGES_PER_STATUS = 10  # Freshdesk search API caps at 300 results (10 pages of 30)
RESOLUTION_SUMMARY_MAX_CHARS = 800


async def _fetch_ticket_ids(client: FreshdeskClient, status_code: int) -> list[int]:
    ids = []
    for page in range(1, MAX_PAGES_PER_STATUS + 1):
        result = await client.search_tickets(f"status:{status_code}", page=page)
        results = result.get("results", [])
        if not results:
            break
        ids.extend(t["id"] for t in results)
        if len(results) < 30:
            break
    return ids


def _last_public_reply(conversations: list[dict]) -> str | None:
    replies = [c for c in conversations if not c.get("private")]
    replies.sort(key=lambda c: c.get("created_at", ""))
    for c in reversed(replies):
        body = strip_html(c.get("body"))
        if body:
            return body[:RESOLUTION_SUMMARY_MAX_CHARS]
    return None


async def _mine_ticket(client: FreshdeskClient, sem: asyncio.Semaphore, ticket_id: int) -> dict | None:
    async with sem:
        try:
            ticket = await client.get_ticket(ticket_id, include_conversations=True)
        except Exception as e:
            print(f"  skip {ticket_id}: {e}")
            return None

    category, product, issue = playbook.extract_category_fields(ticket)
    conversations = ticket.get("conversations") or []
    resolution_summary = _last_public_reply(conversations)
    if not resolution_summary and not category:
        return None  # nothing useful to learn from this one

    return {
        "ticket_id": ticket_id,
        "subject": ticket.get("subject"),
        "category": category,
        "product": product,
        "issue": issue,
        "resolution_summary": resolution_summary or "",
        "source": "historical",
        "resolved_at": ticket.get("updated_at"),
    }


async def main(limit: int | None):
    client = FreshdeskClient()
    already_seen = {
        p["ticket_id"] for p in playbook.iter_patterns() if p.get("source") == "historical"
    }
    print(f"{len(already_seen)} tickets already in the playbook from a prior run.")

    ticket_ids = []
    for status_code, label in ((4, "resolved"), (5, "closed")):
        ids = await _fetch_ticket_ids(client, status_code)
        print(f"Found {len(ids)} {label} tickets.")
        ticket_ids.extend(ids)

    ticket_ids = [t for t in dict.fromkeys(ticket_ids) if t not in already_seen]
    if limit:
        ticket_ids = ticket_ids[:limit]
    print(f"Mining {len(ticket_ids)} new tickets...")

    sem = asyncio.Semaphore(3)
    tasks = [_mine_ticket(client, sem, tid) for tid in ticket_ids]
    written = 0
    for i, coro in enumerate(asyncio.as_completed(tasks), 1):
        entry = await coro
        if entry:
            playbook.append_pattern(entry)
            written += 1
        if i % 25 == 0:
            print(f"  ...{i}/{len(ticket_ids)} processed, {written} patterns written")

    print(f"Done. Wrote {written} new patterns. Total in playbook: {playbook.pattern_count()}")
    await client.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="Cap how many new tickets to mine")
    args = parser.parse_args()
    asyncio.run(main(args.limit))

"""Local knowledge base of how tickets get resolved, grown from live usage
and seeded from historical ticket data (see scripts/bootstrap_patterns.py).

Stored as an append-only JSONL file (see config.playbook_dir), one resolved-ticket pattern per line:
{ticket_id, subject, category, product, issue, resolution_summary, source, resolved_at}
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from freshdesk_mcp.config import pattern_fields, playbook_dir


def patterns_file() -> Path:
    return playbook_dir() / "patterns.jsonl"

def extract_category_fields(ticket: dict) -> tuple[str | None, str | None, str | None]:
    """Category / product / issue for a ticket, from the custom fields configured in
    config.pattern_fields(). Category falls back to the ticket's built-in `type`."""
    custom_fields = ticket.get("custom_fields") or {}

    def first(names: list[str]) -> str | None:
        return next((custom_fields[n] for n in names if custom_fields.get(n)), None)

    fields = pattern_fields()
    category = first(fields["category"]) or ticket.get("type")
    return category, first(fields["product"]), first(fields["issue"])


def append_pattern(entry: dict[str, Any]) -> None:
    path = patterns_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def iter_patterns():
    path = patterns_file()
    if not path.exists():
        return
    with path.open() as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def find_patterns(
    category: str | None = None,
    product: str | None = None,
    issue: str | None = None,
    keyword: str | None = None,
    limit: int = 10,
) -> list[dict]:
    def matches(p: dict) -> bool:
        if category and category.lower() not in (p.get("category") or "").lower():
            return False
        if product and product.lower() not in (p.get("product") or "").lower():
            return False
        if issue and issue.lower() not in (p.get("issue") or "").lower():
            return False
        if keyword:
            haystack = f"{p.get('subject', '')} {p.get('resolution_summary', '')}".lower()
            if keyword.lower() not in haystack:
                return False
        return True

    results = [p for p in iter_patterns() if matches(p)]
    results.sort(key=lambda p: p.get("resolved_at") or "", reverse=True)
    return results[:limit]


def pattern_count() -> int:
    return sum(1 for _ in iter_patterns())

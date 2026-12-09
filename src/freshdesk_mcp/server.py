"""MCP server exposing Freshdesk ticket operations."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

from freshdesk_mcp import config, playbook
from freshdesk_mcp.freshdesk_client import (
    PRIORITY_MAP,
    SOURCE_MAP,
    STATUS_MAP,
    Attachment,
    FreshdeskClient,
    download_attachment,
    ensure_attachments_within_limit,
)
from freshdesk_mcp.text_utils import fix_escaped_html, strip_html

config.load_settings()

logger = logging.getLogger(__name__)

SERVER_INSTRUCTIONS = """\
Rules for working with Freshdesk tickets through these tools:

1. Customer-facing replies are draft-first. Call reply_to_ticket without confirm to get a
   preview and a preview_token, show the full reply in chat and wait. Send with confirm=True and
   that preview_token only after the user separately and explicitly says to send ("send it",
   "yes send", "go ahead and send"). Asking to draft, reply, reword or edit is not approval to
   send. Any change to the body, recipients or attachments needs a new preview.
2. Internal notes are not customer-visible. Post with add_internal_note only when the user asks
   to add or post a note; "draft a note" means show it in chat first.
3. Nothing posted can be edited or deleted through these tools, so get it right before posting.
4. Write bodies as real HTML: <p> per paragraph, <br> for line breaks, <ol>/<ul><li> for lists.
   Never send raw newlines or entity-escaped tags (&lt;p&gt;).
5. Sign replies with the user's own name (see whoami), never a name copied from the thread.
6. Existing CC/BCC recipients are kept automatically by reply_to_ticket; don't drop them.
7. Status can be any status on the account, by name (see list_statuses), e.g.
   "Waiting on Customer Response". When resolving, pass a concrete resolution_summary.
   If the server requires an RCA, resolving fails until the ticket has a private note with the
   root cause: draft one, show it, post it when the user says so, then resolve.
8. Attach files with `attachments` (local paths) or `attachment_urls` (e.g. an attachment url
   from get_ticket, to forward it). Those urls expire after a few hours.
"""

mcp = FastMCP("freshdesk", instructions=SERVER_INSTRUCTIONS)

_client: FreshdeskClient | None = None

BUILTIN_STATUS_CODE = {"open": 2, "pending": 3, "resolved": 4, "closed": 5}
RESOLVED_STATUS_CODES = (4, 5)

# Filled from the account's ticket field config on first use (see _ensure_statuses):
# every agent-side and customer-side label, lower-cased -> status code.
_status_codes: dict[str, int] = dict(BUILTIN_STATUS_CODE)
_status_labels: dict[int, str] = dict(STATUS_MAP)
_statuses_loaded = False
_me: dict | None = None

# Reply previews this server process has shown: token -> expiry (epoch seconds). A send must
# present the token of a preview with identical content, so nothing goes out unseen.
PREVIEW_TTL_SECONDS = 60 * 60
_previews: dict[str, float] = {}


def get_client() -> FreshdeskClient:
    global _client
    if _client is None:
        _client = FreshdeskClient()
    return _client


async def _ensure_statuses() -> None:
    """Load the account's statuses (including custom ones) once per server process."""
    global _statuses_loaded
    if _statuses_loaded:
        return
    try:
        fields = await get_client().list_ticket_fields()
    except Exception:  # noqa: BLE001 - fall back to the four built-in statuses
        logger.exception("Could not load ticket statuses; using built-in ones only")
        return
    for field in fields:
        if field.get("name") != "status":
            continue
        for code, labels in (field.get("choices") or {}).items():
            code = int(code)
            labels = labels if isinstance(labels, list) else [labels]
            _status_labels[code] = labels[0]
            for label in labels:
                _status_codes[str(label).strip().lower()] = code
    _statuses_loaded = True


async def _resolve_status(status: str | int) -> int:
    await _ensure_statuses()
    value = str(status).strip()
    if value.isdigit() and int(value) in _status_labels:
        return int(value)
    code = _status_codes.get(value.lower())
    if code is None:
        raise ValueError(
            f"Unknown status '{status}'. Use one of: {', '.join(_status_labels.values())}"
        )
    return code


def _status_label(code) -> str:
    return _status_labels.get(code, code)


async def _get_me() -> dict:
    """The Freshdesk agent that owns the API key (cached)."""
    global _me
    if _me is None:
        _me = await get_client().get_me()
    return _me


async def _resolve_assignee(assigned_to: str | None) -> tuple[str | None, str | None]:
    """Resolve the `assigned_to` tool arg to (agent_id, assignee_name) — at
    most one is set. None, None means no assignment filter.

    "me" is the configured assignee name when FRESHDESK_ASSIGNEE_FIELD is set (helpdesks
    that route every ticket to a shared agent and track the owner in a custom field),
    otherwise the Freshdesk agent that owns the API key."""
    if not assigned_to or assigned_to.lower() in ("all", "anyone", "any"):
        return None, None
    if assigned_to.lower() == "me":
        if not config.assignee_field():
            return str((await _get_me())["id"]), None
        assigned_to = config.assignee_name()
        if not assigned_to:
            raise ValueError(
                "FRESHDESK_DEFAULT_ASSIGNEE_NAME is not set, so 'me' can't be resolved. Set it to "
                f"your name exactly as in the {config.assignee_field()} dropdown, or pass "
                "assigned_to explicitly."
            )
    if assigned_to.isdigit():
        return assigned_to, None
    if not config.assignee_field():
        raise ValueError(
            "Filtering by name needs FRESHDESK_ASSIGNEE_FIELD (the custom field holding the "
            "owner's name). Pass a numeric Freshdesk agent id instead."
        )
    return None, assigned_to


def _build_ticket_query(
    agent_id: str | None,
    assignee_name: str | None,
    status_code: int | None,
    updated_since: str | None,
) -> str | None:
    parts = []
    if agent_id:
        parts.append(f"agent_id:{agent_id}")
    if assignee_name:
        parts.append(f"{config.assignee_field()}:'{assignee_name}'")
    if status_code:
        parts.append(f"status:{status_code}")
    if updated_since:
        parts.append(f"updated_at:>'{updated_since.split('T')[0]}'")
    return " AND ".join(parts) if parts else None


def _summarize_ticket(t: dict) -> dict:
    return {
        "id": t.get("id"),
        "subject": t.get("subject"),
        "status": _status_label(t.get("status")),
        "priority": PRIORITY_MAP.get(t.get("priority"), t.get("priority")),
        "source": SOURCE_MAP.get(t.get("source"), t.get("source")),
        "requester_id": t.get("requester_id"),
        "group_id": t.get("group_id"),
        "responder_id": t.get("responder_id"),
        "created_at": t.get("created_at"),
        "updated_at": t.get("updated_at"),
        "due_by": t.get("due_by"),
        "fr_due_by": t.get("fr_due_by"),
        "is_escalated": t.get("is_escalated"),
        "fr_escalated": t.get("fr_escalated"),
        "tags": t.get("tags"),
    }


def _summarize_attachment(a: dict) -> dict:
    return {
        "id": a.get("id"),
        "name": a.get("name"),
        "content_type": a.get("content_type"),
        "size": a.get("size"),
        "url": a.get("attachment_url"),
    }


# ---------------------------------------------------------------------------
# Ticket lookup
# ---------------------------------------------------------------------------


@mcp.tool()
async def list_tickets(
    assigned_to: str | None = "me",
    status: str | None = None,
    updated_since: str | None = None,
    page: int = 1,
) -> dict:
    """List tickets, by default only those assigned to you, across any status.

    Args:
        assigned_to: "me" (default) for your own tickets (see whoami for how "me"
            is resolved), "all" for every ticket, another person's exact name in
            the configured assignee field, or a numeric Freshdesk agent id.
        status: Optional status name or code. Any status on the account works,
            including custom ones (see list_statuses), e.g. "open" or
            "Waiting on Customer Response".
        updated_since: ISO date/timestamp, e.g. "2026-07-20". Only tickets
            updated at or after this date are returned.
        page: Page number. Freshdesk's search API returns up to 30 results per
            page, max 300 results (10 pages) total.
    """
    agent_id, assignee_name = await _resolve_assignee(assigned_to)
    status_code = await _resolve_status(status) if status else None
    query = _build_ticket_query(agent_id, assignee_name, status_code, updated_since)

    client = get_client()
    if query:
        result = await client.search_tickets(query, page=page)
        return {
            "total": result.get("total"),
            "tickets": [_summarize_ticket(t) for t in result.get("results", [])],
        }

    tickets = await client.list_tickets(page=page, per_page=30)
    return {"total": None, "tickets": [_summarize_ticket(t) for t in tickets]}


@mcp.tool()
async def search_tickets(query: str, page: int = 1) -> dict:
    """Search tickets using Freshdesk's query syntax.

    Examples:
        status:2 AND priority:3
        priority:>2 AND tag:'billing'
        requester_id:456

    See https://developers.freshdesk.com/api/#filter_tickets for the field
    list and operators.
    """
    await _ensure_statuses()
    result = await get_client().search_tickets(query, page=page)
    return {
        "total": result.get("total"),
        "results": [_summarize_ticket(t) for t in result.get("results", [])],
    }


@mcp.tool()
async def get_ticket(ticket_id: int, include_conversation: bool = True) -> dict:
    """Get full details for a ticket, including the conversation thread (replies + notes)
    and any attachments (on the original ticket and on each reply/note).

    Args:
        ticket_id: The Freshdesk ticket ID.
        include_conversation: If True, includes the full reply/note history
            with HTML stripped to plain text.

    Note: attachment `url` values are time-limited signed download links (a
    few hours), not permanent URLs — fetch them soon after calling this.
    """
    await _ensure_statuses()
    ticket = await get_client().get_ticket(ticket_id, include_conversations=include_conversation)
    result = _summarize_ticket(ticket)
    result["description"] = strip_html(ticket.get("description"))
    result["custom_fields"] = ticket.get("custom_fields", {})
    result["to_emails"] = ticket.get("to_emails", [])
    result["cc_emails"] = ticket.get("cc_emails", [])
    result["ticket_cc_emails"] = ticket.get("ticket_cc_emails", [])
    result["ticket_bcc_emails"] = ticket.get("ticket_bcc_emails", [])
    result["attachments"] = [_summarize_attachment(a) for a in ticket.get("attachments", [])]

    if include_conversation:
        conversations = ticket.get("conversations")
        if conversations is None:
            conversations = await get_client().get_ticket_conversations(ticket_id)
        result["conversation"] = [
            {
                "id": c.get("id"),
                "from": c.get("from_email") or c.get("user_id"),
                "type": "private_note" if c.get("private") else (
                    "note" if c.get("incoming") is False and c.get("source") == 2 else "reply"
                ),
                "body": strip_html(c.get("body")),
                "to_emails": c.get("to_emails", []),
                "cc_emails": c.get("cc_emails", []),
                "bcc_emails": c.get("bcc_emails", []),
                "attachments": [_summarize_attachment(a) for a in c.get("attachments", [])],
                "created_at": c.get("created_at"),
            }
            for c in sorted(conversations, key=lambda c: c.get("created_at", ""))
        ]
    return result


# ---------------------------------------------------------------------------
# Ticket updates
# ---------------------------------------------------------------------------

PRIORITY_CODE = {v.lower(): k for k, v in PRIORITY_MAP.items()}


def _has_rca_note(conversations: list[dict]) -> bool:
    markers = config.rca_markers()
    for c in conversations:
        if not c.get("private"):
            continue
        body = strip_html(c.get("body") or c.get("body_text")).lower()
        if any(m in body for m in markers):
            return True
    return False


async def _ensure_rca_note(ticket_id: int) -> None:
    conversations = await get_client().get_ticket_conversations(ticket_id)
    if not _has_rca_note(conversations):
        raise ValueError(
            f"Ticket {ticket_id} has no RCA note, so it can't be resolved or closed. Draft a "
            "detailed RCA (what happened, where we looked, timeline, root cause, fix, prevention, "
            "open points), show it to the user, post it with add_internal_note when they say so, "
            f"then resolve again. A private note counts as an RCA when it contains: "
            f"{', '.join(repr(m) for m in config.rca_markers())}."
        )


@mcp.tool()
async def update_ticket_status(
    ticket_id: int,
    status: str | None = None,
    priority: str | None = None,
    resolution_summary: str | None = None,
) -> dict:
    """Change a ticket's status and/or priority.

    Args:
        ticket_id: The Freshdesk ticket ID.
        status: Any status on the account, by name or code, including custom
            ones (see list_statuses), e.g. "pending" or
            "Waiting on Activation Team Response". Names match either the
            agent-side or the customer-side label, case-insensitively.
        priority: One of "low", "medium", "high", "urgent".
        resolution_summary: A concrete note on how the ticket was actually
            resolved (the fix/answer given, not just "resolved it"). When
            `status` is "resolved" or "closed" and this is provided, the
            ticket's Category/Product/Query Type plus this summary are
            automatically saved to the local resolution-patterns knowledge
            base (see find_resolution_patterns) — no separate step needed.

    When the server is set to require an RCA (FRESHDESK_REQUIRE_RCA), resolving
    or closing fails unless the ticket has a private note containing the root
    cause (FRESHDESK_RCA_MARKERS, default "root cause").
    """
    if not status and not priority:
        raise ValueError("Pass at least one of status or priority.")
    fields = {}
    resolving = False
    if status:
        code = await _resolve_status(status)
        fields["status"] = code
        resolving = code in RESOLVED_STATUS_CODES
    if resolving and config.require_rca():
        await _ensure_rca_note(ticket_id)
    if priority:
        code = PRIORITY_CODE.get(priority.lower())
        if not code:
            raise ValueError(f"Unknown priority '{priority}'. Use one of: {', '.join(PRIORITY_CODE)}")
        fields["priority"] = code
    updated = await get_client().update_ticket(ticket_id, **fields)

    pattern_logged = False
    if resolving and resolution_summary:
        custom_fields = updated.get("custom_fields")
        if custom_fields is None:
            full = await get_client().get_ticket(ticket_id)
            custom_fields = full.get("custom_fields", {})
        category, product, issue = playbook.extract_category_fields({**updated, "custom_fields": custom_fields})
        playbook.append_pattern({
            "ticket_id": ticket_id,
            "subject": updated.get("subject"),
            "category": category,
            "product": product,
            "issue": issue,
            "resolution_summary": resolution_summary,
            "source": "live",
            "resolved_at": updated.get("updated_at"),
        })
        pattern_logged = True

    result = _summarize_ticket(updated)
    result["pattern_logged"] = pattern_logged
    return result


@mcp.tool()
async def find_resolution_patterns(
    category: str | None = None,
    product: str | None = None,
    issue: str | None = None,
    keyword: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """Look up how similar tickets were resolved before, from the local
    resolution-patterns knowledge base (playbook/patterns.jsonl) — seeded
    from historical tickets and grown from every ticket resolved through
    update_ticket_status since.

    Args:
        category: Match against the ticket's Category field (substring, case-insensitive).
        product: Match against the Product field.
        issue: Match against the Query Type field.
        keyword: Match against the pattern's subject/resolution_summary text.
        limit: Max results to return, most recent first.
    """
    return playbook.find_patterns(
        category=category, product=product, issue=issue, keyword=keyword, limit=limit
    )


@mcp.tool()
async def set_custom_fields(ticket_id: int, custom_fields: dict) -> dict:
    """Set one or more custom field values on a ticket.

    Args:
        ticket_id: The Freshdesk ticket ID.
        custom_fields: Mapping of internal field name to new value, e.g.
            {"cf_category": "Billing"}. Use `list_ticket_fields`
            to find a field's internal `name` and, for dropdowns, valid
            `choices`.

            Some fields are "nested" (a field with dependent sub-fields) —
            `list_ticket_fields` shows a nested field's children under
            `nested_ticket_fields` with their own `name`s. Existing tickets on
            this account show the top-level value can be set alone, but if a
            deeper level needs to be set too, include all levels' names in
            this same call, since Freshdesk expects nested values set
            together.
    """
    updated = await get_client().update_ticket(ticket_id, custom_fields=custom_fields)
    result = _summarize_ticket(updated)
    result["custom_fields"] = updated.get("custom_fields", {})
    return result


# ---------------------------------------------------------------------------
# Replies / notes
# ---------------------------------------------------------------------------


async def _collect_attachments(
    paths: list[str] | None, urls: list[str] | None
) -> list[Attachment] | None:
    files = [Attachment.from_path(p) for p in (paths or [])]
    files += await asyncio.gather(*(download_attachment(u) for u in (urls or [])))
    if not files:
        return None
    ensure_attachments_within_limit(files)
    return files


def _preview_token(ticket_id: int, body: str, cc, bcc, files: list[Attachment] | None) -> str:
    payload = {
        "ticket_id": ticket_id,
        "body": body,
        "cc": cc,
        "bcc": bcc,
        "files": [[f.name, hashlib.sha256(f.content).hexdigest()] for f in files or []],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def _remember_preview(token: str) -> None:
    now = time.time()
    for t, expiry in list(_previews.items()):
        if expiry < now:
            del _previews[t]
    _previews[token] = now + PREVIEW_TTL_SECONDS


def _ensure_previewed(token: str | None, expected: str) -> None:
    if not token:
        raise ValueError(
            "Not sent: confirm=True needs the preview_token from a preview of this exact reply. "
            "Call reply_to_ticket without confirm, show the preview to the user, and send only "
            "after they approve it."
        )
    if token != expected:
        raise ValueError(
            "Not sent: the body, recipients or attachments differ from the preview this token "
            "belongs to. Make a new preview, show it to the user and get approval again."
        )
    if _previews.get(token, 0) < time.time():
        raise ValueError(
            "Not sent: this preview has expired or was made in another session. Make a new "
            "preview, show it to the user and get approval again."
        )


def _describe_attachments(files: list[Attachment] | None) -> list[dict] | None:
    if not files:
        return None
    return [{"name": f.name, "size_kb": round(f.size / 1024, 1)} for f in files]


@mcp.tool()
async def reply_to_ticket(
    ticket_id: int,
    body: str,
    cc_emails: list[str] | None = None,
    bcc_emails: list[str] | None = None,
    attachments: list[str] | None = None,
    attachment_urls: list[str] | None = None,
    confirm: bool = False,
    preview_token: str | None = None,
) -> dict:
    """Preview, then send, a public reply to the ticket's requester (visible to the customer).

    This is a two-step, human-in-the-loop send: a call with `confirm=False`
    (the default) NEVER contacts Freshdesk — it only returns a preview of
    exactly what would be sent (body, and CC/BCC merged with whatever's
    already on the ticket) for a human to review. Only a second, separate
    call with `confirm=True` actually sends it. An assistant must show the
    preview to the user verbatim and get explicit, separate approval
    ("send it") before ever calling this with confirm=True — a request to
    "draft"/"reply to"/"respond to" a ticket is NOT itself that approval.

    Args:
        ticket_id: The Freshdesk ticket ID.
        body: Reply body. HTML is allowed (use real `<p>`/`<br>` tags, not
            HTML-entity-escaped ones like `&lt;p&gt;` — those would show up
            as literal text to the customer); plain text also works.
        cc_emails: Optional additional recipients to CC, merged with the
            ticket's existing CC list automatically.
        bcc_emails: Optional additional recipients to BCC, merged with the
            ticket's existing BCC list automatically.
        attachments: Optional local file paths to attach (must already exist
            on disk, e.g. a report or screenshot you generated).
        attachment_urls: Optional URLs to download and attach, e.g. an
            attachment `url` from get_ticket to forward a file from this or
            another ticket. Those links expire a few hours after get_ticket.
        confirm: Must be explicitly True to actually send. False (default)
            only returns a preview.
        preview_token: Required with confirm=True: the token returned by the
            preview of this exact reply (same body, recipients, attachments),
            made in this session within the last hour.

    Attachments together must be 20 MB or less. The preview downloads and
    checks them, so a bad path or expired link shows up before sending.
    """
    body = fix_escaped_html(body)
    files = await _collect_attachments(attachments, attachment_urls)
    ticket = await get_client().get_ticket(ticket_id)
    existing_cc = ticket.get("cc_emails") or ticket.get("ticket_cc_emails") or []
    existing_bcc = ticket.get("ticket_bcc_emails") or []
    merged_cc = sorted(set((cc_emails or []) + existing_cc)) or None
    merged_bcc = sorted(set((bcc_emails or []) + existing_bcc)) or None
    token = _preview_token(ticket_id, body, merged_cc, merged_bcc, files)

    if not confirm:
        _remember_preview(token)
        return {
            "status": "PREVIEW_ONLY_NOT_SENT",
            "message": (
                "Nothing was sent. Show this exact body and recipient list to the human user "
                "and wait for their explicit approval to send. Only call reply_to_ticket again "
                "with confirm=True and this preview_token, after that approval, to send it."
            ),
            "preview_token": token,
            "ticket_id": ticket_id,
            "body": body,
            "cc_emails": merged_cc,
            "bcc_emails": merged_bcc,
            "attachments": _describe_attachments(files),
        }

    _ensure_previewed(preview_token, token)
    reply = await get_client().reply_to_ticket(
        ticket_id, body, cc_emails=merged_cc, bcc_emails=merged_bcc, attachments=files
    )
    _previews.pop(token, None)
    return {"id": reply.get("id"), "ticket_id": ticket_id, "created_at": reply.get("created_at")}


@mcp.tool()
async def add_internal_note(
    ticket_id: int,
    body: str,
    notify_emails: list[str] | None = None,
    attachments: list[str] | None = None,
    attachment_urls: list[str] | None = None,
) -> dict:
    """Add a private internal note to the ticket (not visible to the customer).

    Args:
        ticket_id: The Freshdesk ticket ID.
        body: Note body. HTML is allowed (use real `<p>`/`<br>` tags, not
            HTML-entity-escaped ones); plain text also works.
        notify_emails: Agent emails to notify about this note.
        attachments: Optional local file paths to attach (must already exist
            on disk).
        attachment_urls: Optional URLs to download and attach, e.g. an
            attachment `url` from get_ticket. Total attachments: 20 MB max.
    """
    body = fix_escaped_html(body)
    files = await _collect_attachments(attachments, attachment_urls)
    note = await get_client().add_note(
        ticket_id, body, private=True, notify_emails=notify_emails, attachments=files
    )
    return {
        "id": note.get("id"),
        "ticket_id": ticket_id,
        "created_at": note.get("created_at"),
        "attachments": _describe_attachments(files),
    }


# ---------------------------------------------------------------------------
# Field validation
# ---------------------------------------------------------------------------


@mcp.tool()
async def validate_ticket_fields(
    ticket_id: int,
    extra_required_fields: list[str] | None = None,
) -> dict:
    """Check a ticket against Freshdesk's configured required fields and report what's missing.

    Uses each field's `required_for_closure` / `required_for_agents` flags from
    the account's ticket field configuration. Custom fields are looked up under
    the ticket's `custom_fields`; default fields (status, priority, group, etc.)
    are looked up on the ticket directly.

    Args:
        ticket_id: The Freshdesk ticket ID.
        extra_required_fields: Additional field names (Freshdesk internal
            names, e.g. "cf_order_id") to treat as required even if Freshdesk's
            own configuration doesn't mark them so.
    """
    await _ensure_statuses()
    client = get_client()
    ticket, field_defs = await asyncio.gather(
        client.get_ticket(ticket_id), client.list_ticket_fields()
    )

    custom_fields = ticket.get("custom_fields") or {}
    required_names = set(extra_required_fields or [])
    field_label_by_name = {}

    for f in field_defs:
        name = f.get("name")
        field_label_by_name[name] = f.get("label") or name
        if f.get("required_for_closure") or f.get("required_for_agents"):
            required_names.add(name)

    missing = []
    present = []
    for name in sorted(required_names):
        if name in ticket:
            value = ticket.get(name)
        else:
            value = custom_fields.get(name)
        is_empty = value is None or value == "" or (isinstance(value, list) and not value)
        entry = {"name": name, "label": field_label_by_name.get(name, name), "value": value}
        (missing if is_empty else present).append(entry)

    return {
        "ticket_id": ticket_id,
        "status": _status_label(ticket.get("status")),
        "all_required_fields_present": not missing,
        "missing_fields": missing,
        "present_fields": present,
    }


@mcp.tool()
async def list_ticket_fields() -> list[dict]:
    """List all ticket field definitions configured on this Freshdesk account,
    including which are required for agents / for ticket closure."""
    fields = await get_client().list_ticket_fields()
    return [
        {
            "name": f.get("name"),
            "label": f.get("label"),
            "type": f.get("type"),
            "default": f.get("default"),
            "required_for_agents": f.get("required_for_agents"),
            "required_for_closure": f.get("required_for_closure"),
            "choices": f.get("choices"),
        }
        for f in fields
    ]


# ---------------------------------------------------------------------------
# Triage helpers
# ---------------------------------------------------------------------------


@mcp.tool()
async def check_sla_status(assigned_to: str | None = "me", page: int = 1) -> dict:
    """Scan tickets for SLA risk: overdue resolution, overdue first response, or already escalated.

    Args:
        assigned_to: "me" (default) for your own tickets, "all" for every
            ticket, another person's exact name in the configured assignee
            field, or a numeric Freshdesk agent id.
        page: Page number. Freshdesk's search API returns up to 30 results per
            page when `assigned_to` is set; use `list_tickets` first if you
            need more than 300 total results (10 pages).
    """
    agent_id, assignee_name = await _resolve_assignee(assigned_to)
    await _ensure_statuses()
    client = get_client()
    query = _build_ticket_query(agent_id, assignee_name, None, None)
    if query:
        result = await client.search_tickets(query, page=page)
        tickets = result.get("results", [])
    else:
        tickets = await client.list_tickets(page=page, per_page=50)
    now = datetime.now(timezone.utc)

    def _parse(ts: str | None) -> datetime | None:
        if not ts:
            return None
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))

    flagged = []
    for t in tickets:
        if t.get("status") in RESOLVED_STATUS_CODES:
            continue
        due_by = _parse(t.get("due_by"))
        fr_due_by = _parse(t.get("fr_due_by"))
        reasons = []
        if t.get("is_escalated"):
            reasons.append("resolution SLA breached")
        elif due_by and due_by < now:
            reasons.append("resolution overdue")
        if t.get("fr_escalated"):
            reasons.append("first response SLA breached")
        elif fr_due_by and fr_due_by < now:
            reasons.append("first response overdue")
        if reasons:
            entry = _summarize_ticket(t)
            entry["reasons"] = reasons
            flagged.append(entry)

    return {
        "scanned": len(tickets),
        "flagged_count": len(flagged),
        "flagged": flagged,
    }


# ---------------------------------------------------------------------------
# Account / user info
# ---------------------------------------------------------------------------


@mcp.tool()
async def list_statuses() -> list[dict]:
    """List every ticket status on the account, including custom ones such as
    "Waiting on Customer Response". Pass the `name` (or `code`) to
    update_ticket_status or list_tickets."""
    await _ensure_statuses()
    names_by_code: dict[int, list[str]] = {}
    for label, code in _status_codes.items():
        names_by_code.setdefault(code, []).append(label)
    return [
        {"code": code, "name": name, "accepted_names": sorted(names_by_code.get(code, []))}
        for code, name in sorted(_status_labels.items())
    ]


@mcp.tool()
async def whoami() -> dict:
    """Who this server acts for: how assigned_to="me" is resolved, and the name to
    sign replies with. Check this before drafting a reply."""
    me = await _get_me()
    agent_name = (me.get("contact") or {}).get("name")
    return {
        "freshdesk_domain": os.environ.get("FRESHDESK_DOMAIN"),
        "api_key_agent": {"id": me.get("id"), "name": agent_name},
        "assignee_field": config.assignee_field(),
        "assignee_name": config.assignee_name(),
        "me_means": (
            f"{config.assignee_field()} = {config.assignee_name()!r}"
            if config.assignee_field()
            else f"tickets assigned to agent {me.get('id')} ({agent_name})"
        ),
        "signature_name": config.signature_name() or (agent_name.split()[0] if agent_name else None),
        "pattern_fields": config.pattern_fields(),
        "patterns_file": str(playbook.patterns_file()),
        "patterns_count": playbook.pattern_count(),
    }


def main():
    mcp.run()


if __name__ == "__main__":
    main()

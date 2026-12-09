import asyncio

import pytest

import freshdesk_mcp.server as server

TICKET = {"id": 9, "subject": "s", "status": 2, "priority": 1, "cc_emails": ["cc@x.com"], "custom_fields": {}}


class FakeClient:
    def __init__(self, conversations=()):
        self.conversations = list(conversations)
        self.sent = []
        self.updated = []

    async def get_ticket(self, ticket_id, include_conversations=False):
        return dict(TICKET)

    async def get_ticket_conversations(self, ticket_id):
        return self.conversations

    async def update_ticket(self, ticket_id, **fields):
        self.updated.append(fields)
        return {**TICKET, **fields}

    async def reply_to_ticket(self, ticket_id, body, **kwargs):
        self.sent.append(body)
        return {"id": 1, "created_at": "now"}


@pytest.fixture
def client(monkeypatch):
    c = FakeClient()
    monkeypatch.setattr(server, "_client", c)
    monkeypatch.setattr(server, "_statuses_loaded", True)
    server._previews.clear()
    return c


def run(coro):
    return asyncio.run(coro)


# --- send guard ---------------------------------------------------------------


def test_confirm_without_preview_is_refused(client):
    with pytest.raises(ValueError, match="preview_token"):
        run(server.reply_to_ticket(9, "<p>Hi</p>", confirm=True))
    assert client.sent == []


def test_send_after_preview(client):
    preview = run(server.reply_to_ticket(9, "<p>Hi</p>"))
    assert preview["status"] == "PREVIEW_ONLY_NOT_SENT" and client.sent == []
    run(server.reply_to_ticket(9, "<p>Hi</p>", confirm=True, preview_token=preview["preview_token"]))
    assert client.sent == ["<p>Hi</p>"]


def test_changed_body_needs_new_preview(client):
    preview = run(server.reply_to_ticket(9, "<p>Hi</p>"))
    with pytest.raises(ValueError, match="differ"):
        run(server.reply_to_ticket(9, "<p>Hi again</p>", confirm=True, preview_token=preview["preview_token"]))
    assert client.sent == []


def test_token_is_single_use_and_session_bound(client):
    preview = run(server.reply_to_ticket(9, "<p>Hi</p>"))
    run(server.reply_to_ticket(9, "<p>Hi</p>", confirm=True, preview_token=preview["preview_token"]))
    with pytest.raises(ValueError, match="expired"):
        run(server.reply_to_ticket(9, "<p>Hi</p>", confirm=True, preview_token=preview["preview_token"]))
    assert len(client.sent) == 1


def test_expired_preview_is_refused(client, monkeypatch):
    preview = run(server.reply_to_ticket(9, "<p>Hi</p>"))
    monkeypatch.setattr(server.time, "time", lambda: 10**12)
    with pytest.raises(ValueError, match="expired"):
        run(server.reply_to_ticket(9, "<p>Hi</p>", confirm=True, preview_token=preview["preview_token"]))


# --- RCA check ----------------------------------------------------------------


def test_resolve_without_rca_is_refused(client, monkeypatch):
    monkeypatch.setenv("FRESHDESK_REQUIRE_RCA", "true")
    client.conversations = [
        {"private": False, "body": "<p>Root cause: shared with customer</p>"},
        {"private": True, "body": "<p>Looked at logs</p>"},
    ]
    with pytest.raises(ValueError, match="no RCA note"):
        run(server.update_ticket_status(9, status="resolved"))
    assert client.updated == []


def test_resolve_with_rca(client, monkeypatch):
    monkeypatch.setenv("FRESHDESK_REQUIRE_RCA", "true")
    client.conversations = [{"private": True, "body": "<p><b>Root Cause</b><br>Mandate re-setup</p>"}]
    run(server.update_ticket_status(9, status="closed"))
    assert client.updated == [{"status": 5}]


def test_custom_markers_and_other_statuses(client, monkeypatch):
    monkeypatch.setenv("FRESHDESK_REQUIRE_RCA", "true")
    monkeypatch.setenv("FRESHDESK_RCA_MARKERS", "RCA, cause")
    client.conversations = [{"private": True, "body": "RCA attached"}]
    run(server.update_ticket_status(9, status="resolved"))
    client.conversations = []
    run(server.update_ticket_status(9, status="pending"))  # not resolving: no check
    assert [u["status"] for u in client.updated] == [4, 3]


def test_rca_not_required_by_default(client, monkeypatch):
    monkeypatch.delenv("FRESHDESK_REQUIRE_RCA", raising=False)
    run(server.update_ticket_status(9, status="resolved"))
    assert client.updated == [{"status": 4}]

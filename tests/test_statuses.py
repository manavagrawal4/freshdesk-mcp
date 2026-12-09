import asyncio

import pytest

import freshdesk_mcp.server as server

STATUS_FIELD = {
    "name": "status",
    "choices": {
        "2": ["Open", "Open"],
        "3": ["Pending", "Pending"],
        "4": ["Resolved", "Resolved"],
        "5": ["Closed", "Closed"],
        "11": ["Waiting on Billing Team", "Awaiting Billing Response"],
    },
}


class FakeClient:
    def __init__(self, fields=None, fail=False):
        self.fields = fields or [STATUS_FIELD]
        self.fail = fail

    async def list_ticket_fields(self):
        if self.fail:
            raise RuntimeError("boom")
        return self.fields


@pytest.fixture(autouse=True)
def reset_statuses(monkeypatch):
    monkeypatch.setattr(server, "_status_codes", dict(server.BUILTIN_STATUS_CODE))
    monkeypatch.setattr(server, "_status_labels", dict(server.STATUS_MAP))
    monkeypatch.setattr(server, "_statuses_loaded", False)


def resolve(value, client=None):
    server._client = client or FakeClient()
    try:
        return asyncio.run(server._resolve_status(value))
    finally:
        server._client = None


def test_builtin_status_by_name():
    assert resolve("pending") == 3


def test_custom_status_by_agent_label_case_insensitive():
    assert resolve("waiting on billing team") == 11


def test_custom_status_by_customer_label():
    assert resolve("Awaiting Billing Response") == 11


def test_status_by_code():
    assert resolve(11) == 11
    assert resolve("11") == 11


def test_unknown_status_lists_valid_names():
    with pytest.raises(ValueError, match="Waiting on Billing Team"):
        resolve("bogus")


def test_unknown_code_is_rejected():
    with pytest.raises(ValueError):
        resolve(99)


def test_falls_back_to_builtin_statuses_when_fields_fail():
    assert resolve("resolved", client=FakeClient(fail=True)) == 4
    with pytest.raises(ValueError):
        resolve("Waiting on Billing Team", client=FakeClient(fail=True))

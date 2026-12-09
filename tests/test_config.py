import asyncio

import pytest

import freshdesk_mcp.server as server
from freshdesk_mcp import config, playbook

ENV_VARS = [
    "FRESHDESK_ASSIGNEE_FIELD",
    "FRESHDESK_DEFAULT_ASSIGNEE_NAME",
    "FRESHDESK_SIGNATURE_NAME",
    "FRESHDESK_CATEGORY_FIELD",
    "FRESHDESK_PRODUCT_FIELD",
    "FRESHDESK_ISSUE_FIELD",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(server, "_me", {"id": 42, "contact": {"name": "Shared Agent"}})


def resolve(value):
    return asyncio.run(server._resolve_assignee(value))


def test_me_without_assignee_field_is_the_api_key_agent():
    assert resolve("me") == ("42", None)


def test_me_with_assignee_field_uses_configured_name(monkeypatch):
    monkeypatch.setenv("FRESHDESK_ASSIGNEE_FIELD", "cf_assigned_to")
    monkeypatch.setenv("FRESHDESK_DEFAULT_ASSIGNEE_NAME", "Asha Rao")
    assert resolve("me") == (None, "Asha Rao")
    assert server._build_ticket_query(None, "Asha Rao", 2, None) == "cf_assigned_to:'Asha Rao' AND status:2"


def test_me_with_assignee_field_but_no_name_errors(monkeypatch):
    monkeypatch.setenv("FRESHDESK_ASSIGNEE_FIELD", "cf_assigned_to")
    with pytest.raises(ValueError, match="FRESHDESK_DEFAULT_ASSIGNEE_NAME"):
        resolve("me")


def test_name_filter_needs_assignee_field():
    with pytest.raises(ValueError, match="FRESHDESK_ASSIGNEE_FIELD"):
        resolve("Asha Rao")


def test_all_and_numeric():
    assert resolve("all") == (None, None)
    assert resolve("123") == ("123", None)


def test_signature_defaults_to_first_name(monkeypatch):
    assert config.signature_name() is None
    monkeypatch.setenv("FRESHDESK_DEFAULT_ASSIGNEE_NAME", "Asha Rao")
    assert config.signature_name() == "Asha"
    monkeypatch.setenv("FRESHDESK_SIGNATURE_NAME", "Asha R.")
    assert config.signature_name() == "Asha R."


def test_pattern_fields_default_to_ticket_type():
    ticket = {"type": "Refund", "custom_fields": {"cf_x": "y"}}
    assert playbook.extract_category_fields(ticket) == ("Refund", None, None)


def test_pattern_fields_from_config_with_fallback(monkeypatch):
    monkeypatch.setenv("FRESHDESK_CATEGORY_FIELD", "cf_category, cf_old_category")
    monkeypatch.setenv("FRESHDESK_PRODUCT_FIELD", "cf_product")
    ticket = {"type": "Refund", "custom_fields": {"cf_category": None, "cf_old_category": "Billing", "cf_product": "Pay"}}
    assert playbook.extract_category_fields(ticket) == ("Billing", "Pay", None)

"""Thin async client for the Freshdesk API v2."""

from __future__ import annotations

import asyncio
import mimetypes
import os
from pathlib import Path
from typing import Any

import httpx

# https://developers.freshdesk.com/api/#ticket_attributes
STATUS_MAP = {2: "Open", 3: "Pending", 4: "Resolved", 5: "Closed"}
PRIORITY_MAP = {1: "Low", 2: "Medium", 3: "High", 4: "Urgent"}
SOURCE_MAP = {1: "Email", 2: "Portal", 3: "Phone", 7: "Chat", 9: "Feedback Widget", 10: "Outbound Email"}


class FreshdeskError(RuntimeError):
    def __init__(self, status_code: int, payload: Any):
        self.status_code = status_code
        self.payload = payload
        super().__init__(f"Freshdesk API error {status_code}: {payload}")


# Freshdesk rejects a reply/note whose attachments add up to more than 20 MB.
MAX_ATTACHMENTS_BYTES = 20 * 1024 * 1024


class Attachment:
    """A file to upload: a name and its bytes."""

    def __init__(self, name: str, content: bytes):
        self.name = name
        self.content = content

    @property
    def size(self) -> int:
        return len(self.content)

    @classmethod
    def from_path(cls, p: str) -> "Attachment":
        path = Path(p).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Attachment not found: {p}")
        return cls(path.name, path.read_bytes())


def ensure_attachments_within_limit(attachments: list[Attachment]) -> None:
    total = sum(a.size for a in attachments)
    if total > MAX_ATTACHMENTS_BYTES:
        raise ValueError(
            f"Attachments total {total / 1024 / 1024:.1f} MB; Freshdesk allows at most 20 MB per reply/note."
        )


def _build_attachment_files(attachments: list[Attachment]) -> list[tuple[str, tuple[str, bytes, str]]]:
    ensure_attachments_within_limit(attachments)
    return [
        (
            "attachments[]",
            (a.name, a.content, mimetypes.guess_type(a.name)[0] or "application/octet-stream"),
        )
        for a in attachments
    ]


async def download_attachment(url: str, name: str | None = None) -> Attachment:
    """Download a file from a URL, e.g. an attachment `url` returned by get_ticket.

    Uses a separate client with no Freshdesk credentials: get_ticket's attachment
    URLs are pre-signed storage links, and the API key must not be sent to them.
    """
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()
    if not name:
        name = Path(httpx.URL(url).path).name or "attachment"
    return Attachment(name, resp.content)


class FreshdeskClient:
    def __init__(self, domain: str | None = None, api_key: str | None = None):
        domain = domain or os.environ.get("FRESHDESK_DOMAIN")
        api_key = api_key or os.environ.get("FRESHDESK_API_KEY")
        if not domain or not api_key:
            raise RuntimeError(
                "FRESHDESK_DOMAIN and FRESHDESK_API_KEY must be set (env vars or .env file)."
            )
        if not domain.endswith(".freshdesk.com"):
            domain = f"{domain}.freshdesk.com"
        self.base_url = f"https://{domain}/api/v2"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            auth=(api_key, "X"),
            timeout=30.0,
        )

    async def aclose(self):
        await self._client.aclose()

    async def _request(self, method: str, path: str, max_retries: int = 5, **kwargs) -> Any:
        for attempt in range(max_retries + 1):
            resp = await self._client.request(method, path, **kwargs)
            if resp.status_code == 429 and attempt < max_retries:
                wait = float(resp.headers.get("Retry-After", 2 * (attempt + 1)))
                await asyncio.sleep(wait)
                continue
            break
        if resp.status_code >= 400:
            try:
                payload = resp.json()
            except ValueError:
                payload = resp.text
            raise FreshdeskError(resp.status_code, payload)
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    # ---- tickets -------------------------------------------------------

    async def list_tickets(
        self,
        filter: str | None = None,
        updated_since: str | None = None,
        page: int = 1,
        per_page: int = 30,
        order_by: str = "updated_at",
        order_type: str = "desc",
    ) -> list[dict]:
        params = {
            "page": page,
            "per_page": per_page,
            "order_by": order_by,
            "order_type": order_type,
        }
        if filter:
            params["filter"] = filter
        if updated_since:
            params["updated_since"] = updated_since
        return await self._request("GET", "/tickets", params=params)

    async def search_tickets(self, query: str, page: int = 1) -> dict:
        """query uses Freshdesk's search syntax, e.g. status:2 AND priority:>2"""
        return await self._request(
            "GET", "/search/tickets", params={"query": f'"{query}"', "page": page}
        )

    async def get_ticket(self, ticket_id: int, include_conversations: bool = False) -> dict:
        params = {}
        if include_conversations:
            params["include"] = "conversations,requester"
        return await self._request("GET", f"/tickets/{ticket_id}", params=params)

    async def get_ticket_conversations(self, ticket_id: int) -> list[dict]:
        return await self._request("GET", f"/tickets/{ticket_id}/conversations")

    async def update_ticket(self, ticket_id: int, **fields) -> dict:
        return await self._request("PUT", f"/tickets/{ticket_id}", json=fields)

    async def reply_to_ticket(
        self,
        ticket_id: int,
        body: str,
        cc_emails: list[str] | None = None,
        bcc_emails: list[str] | None = None,
        attachments: list[Attachment] | None = None,
    ) -> dict:
        if attachments:
            data = [("body", body)]
            data += [("cc_emails[]", e) for e in (cc_emails or [])]
            data += [("bcc_emails[]", e) for e in (bcc_emails or [])]
            files = _build_attachment_files(attachments)
            return await self._request(
                "POST", f"/tickets/{ticket_id}/reply", data=data, files=files
            )
        payload: dict[str, Any] = {"body": body}
        if cc_emails:
            payload["cc_emails"] = cc_emails
        if bcc_emails:
            payload["bcc_emails"] = bcc_emails
        return await self._request("POST", f"/tickets/{ticket_id}/reply", json=payload)

    async def add_note(
        self,
        ticket_id: int,
        body: str,
        private: bool = True,
        notify_emails: list[str] | None = None,
        attachments: list[Attachment] | None = None,
    ) -> dict:
        if attachments:
            data = [("body", body), ("private", str(private).lower())]
            data += [("notify_emails[]", e) for e in (notify_emails or [])]
            files = _build_attachment_files(attachments)
            return await self._request(
                "POST", f"/tickets/{ticket_id}/notes", data=data, files=files
            )
        payload: dict[str, Any] = {"body": body, "private": private}
        if notify_emails:
            payload["notify_emails"] = notify_emails
        return await self._request("POST", f"/tickets/{ticket_id}/notes", json=payload)

    # ---- fields / metadata ---------------------------------------------

    async def list_ticket_fields(self) -> list[dict]:
        return await self._request("GET", "/ticket_fields")

    async def get_me(self) -> dict:
        """The agent that owns the API key."""
        return await self._request("GET", "/agents/me")

    async def list_agents(self) -> list[dict]:
        return await self._request("GET", "/agents")

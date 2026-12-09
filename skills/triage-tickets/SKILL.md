---
name: triage-tickets
description: Check your assigned Freshdesk tickets, summarize each, and draft initial replies using past resolution patterns. Use when asked to "check my tickets", "triage", or "what's pending on Freshdesk".
---

Invoke the `freshdesk-triage` subagent (Agent tool) to check your open, pending and waiting
Freshdesk tickets. It summarizes each, looks up similar past resolutions, and drafts (never sends)
an initial reply for tickets needing attention. It only has read-only tools.

Report its findings in full, one section per ticket: ticket id and link, summary, SLA state,
matched past tickets (if any) and the draft reply. Don't compress the drafts away; the user needs
to read them before anything goes out.

After that, follow `freshdesk-rules`:

- Send a draft only when the user says to send that specific one (`reply_to_ticket`, from this
  session; the subagent cannot write).
- When the user resolves a ticket and says how, call `update_ticket_status` with
  `status="resolved"` and a concrete `resolution_summary` so the team's pattern base grows.
- If `validate_ticket_fields` flags a missing Category, offer to set it with `set_custom_fields`
  once the user confirms the value.

If a scheduled digest exists (`~/.local/share/freshdesk-mcp/triage/latest.md`, from
`daily-triage`), offer to start from it instead of re-investigating.

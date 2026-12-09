---
name: handle-ticket
description: End-to-end workflow for working one Freshdesk ticket — read it, look up similar past tickets, investigate, write a detailed internal note, draft a plain-language reply, then set the right status. Use when given a ticket link or number with "check this ticket", "look into", "handle" or "work on".
---

# Handle a ticket

Follow `freshdesk-rules` throughout (draft-first replies, HTML bodies, your own signature).

## 1. Read

- Take the number from the link (`https://<domain>/a/tickets/12345` → `12345`) and call
  `get_ticket`. Read the whole thread, not just the description: the real ask is often in the
  latest message.
- Note who is asking (customer, partner, internal team), the IDs they gave (account, order,
  payment) and the exact question. Restate the question in one line before investigating.

## 2. Look for precedent

- `find_resolution_patterns` with the product/issue and a keyword from the subject. If a past
  ticket matches, use its resolution as a lead, not as the answer; cite the ticket id.

## 3. Investigate

- Use whatever the question needs: production logs, the admin/dashboard, a read-only DB or shell
  query, the code. Prefer history/audit tables to answer "when and who changed this".
- Keep a running list of facts with sources and timestamps (state the timezone; convert UTC to the
  customer's timezone in replies).
- If you need data only the user can fetch (a shell or DB query), give them the exact query and
  explain how to read the output. Don't guess the result.
- Don't change production data without the user's explicit go-ahead.

## 4. Report back in chat first

Give the user:

1. **What happened**: the root cause in 2–5 bullets, with evidence (IDs, times, source).
2. **Draft reply**: plain language, signed with your name (`whoami`).
3. **Open points**: anything unconfirmed.

Wait for direction. Typical next asks: "add a detailed internal note", "send it", "mark as waiting
on X".

## 5. Internal note (when asked)

Use this shape, in HTML:

- **Question**: what was asked, by whom.
- **Where we looked**: queries, tables, log searches, code paths (file + function).
- **Findings**: timeline with timestamps and IDs.
- **Root cause**.
- **Action taken**: what was changed or sent, with counts.
- **Open points / follow-ups**.

## 6. Reply and status

- Send only after "send it" (see `freshdesk-rules`).
- Then set the status that says who acts next (`list_statuses`), or resolve with a concrete
  `resolution_summary` once nothing is pending.

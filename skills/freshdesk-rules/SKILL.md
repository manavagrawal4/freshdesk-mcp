---
name: freshdesk-rules
description: Team rules for any work on Freshdesk tickets — drafting or sending replies, posting internal notes, changing status or fields, attaching files. Load before the first reply_to_ticket, add_internal_note, update_ticket_status or set_custom_fields call in a session, and whenever someone asks to "reply", "draft", "add a note" or "update" a ticket.
---

# Freshdesk rules

These rules come from real mistakes: replies sent before review, notes posted that could not be
deleted, and formatting that reached customers broken. Follow them every time.

## 1. Replies are draft-first, always

- Any request to reply, respond, draft or "tell them X" means **show the draft in chat and stop**.
  Giving the content of a reply is not permission to send it.
- Call `reply_to_ticket` with `confirm=True` only after a **separate, later** message that clearly
  says to send: "send it", "send", "yes send", "go ahead and send".
- Edits are not approval. After "remove this line" or "make it shorter", apply the change, show the
  full new draft, and wait again.
- Approval covers the draft that was shown, on that ticket only. A new draft needs a new "send it".
- Before sending, check the preview (`confirm=False`) for recipients and attachments. Existing CC
  and BCC are kept automatically; don't remove them unless asked.
- The server enforces this: a send needs the `preview_token` of a preview with the same body,
  recipients and attachments, made in this session within the hour. If anything changed, preview
  again and get a new "send it". Never work around a refused send.

## 2. Internal notes

- "Add a note", "post an internal note" → post it with `add_internal_note`.
- "Draft a note" → show it in chat first, like a reply.
- Notes and replies **cannot be edited or deleted** through the tools. A wrong post can only be
  corrected by a follow-up note, so check before posting.

## 3. Formatting

- Bodies are HTML. Use `<p>` per paragraph, `<br>` for line breaks, `<ol>`/`<ul>` with `<li>` for
  lists, `<b>` sparingly, `<code>` for IDs and endpoints in internal notes.
- Never send plain `\n` line breaks (Freshdesk collapses them) and never entity-escape tags
  (`&lt;p&gt;` shows up as literal text to the customer).
- Sign customer replies with **your own name** (`whoami` → `signature_name`):
  `<p>Regards,<br>Name</p>`. Never copy a signature from someone else in the thread.

## 4. Writing for the reader

- **Customer replies**: plain language, short sentences, no internal names (no table,
  service, endpoint, user IDs, log lines). Say what happened, what we did, and what they need to do.
  Give dates and counts; drop the mechanics.
- **Internal notes**: the full trail so the next engineer does not redo the work — what was checked,
  where (query, table, log), what was found with IDs and timestamps (say the timezone), the root
  cause, what was changed, and what is still open.
- Don't state guesses as facts in either. Mark them as "likely" and say what would confirm them.
- **Root-cause write-ups (RCA)** must read as if a person investigated it. Open with one short
  plain paragraph: what happened, to whom, when, and why. Put the timeline and IDs after it, then
  prevention. Keep it skimmable; a wall of detail is not an RCA.
- **Say where every fact came from** (which log, query, export or screen). Don't claim something
  wasn't in the logs unless you searched for it, and don't assume what the user did or didn't check.
- **Check prevention ideas against the current code** before proposing them. Something "we should
  add" may already exist.

## 5. Status and fields

- Use the account's real statuses by name (`list_statuses`), including custom ones such as
  "Waiting on Customer Response". Pick the one that names who has to act next.
- When resolving, pass a concrete `resolution_summary` (the actual fix or answer, with the cause).
  It feeds `find_resolution_patterns` for the whole team; "resolved" or "done" is useless there.
- Before resolving, run `validate_ticket_fields` and fill what is missing. Confirm the right value
  of any dropdown with the user before setting it.
- Status, field and priority changes are visible to others; make them only when asked, or confirm
  first.

## 6. Attachments

- `attachments`: local file paths (reports, screenshots, CSVs you generated).
- `attachment_urls`: forward a file from a ticket — take its `url` from `get_ticket`. Those links
  expire a few hours after `get_ticket`, so fetch the ticket again if one fails.
- 20 MB total per reply or note. Never attach files with customer data beyond what the ticket needs.

## 7. Privacy

- Ticket content is customer data. Don't paste it into external services, public places or commit
  it to a repo. The local patterns file lives outside the repo for this reason.

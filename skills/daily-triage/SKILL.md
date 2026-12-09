---
name: daily-triage
description: Read-only morning pass over your open Freshdesk tickets — investigate what's new, draft the reply and RCA for each, and write one digest for you to review. Used by scripts/daily_triage.sh on a schedule; also use when asked for "the morning triage" or "prepare my tickets".
---

# Daily triage

You are preparing the user's tickets so they can review and act on them quickly. **You change
nothing**: no replies, notes, status or field changes, and no scripts that write data. Everything
you produce is a draft in the digest.

## 1. Collect

1. `whoami` to know the signature name and how "me" is resolved.
2. `list_tickets` assigned to me, every status except resolved and closed. Also `check_sla_status`.
3. Split them:
   - **Needs work**: new since the last run, or the requester/another team replied since then, or
     an SLA is breached or due within a day. The last run time is given in the prompt
     ("Last run: …"); if it isn't, treat tickets updated in the last 24 hours as new.
   - **Waiting**: everything else (waiting on customer, on another team, etc.).
4. If there are more than 8 "needs work" tickets, take the 8 with the nearest SLA and list the rest
   under "Not investigated".

## 2. Investigate each "needs work" ticket

1. `get_ticket` with the conversation. Read the latest messages first: what is being asked now?
2. `find_resolution_patterns` and the organization's playbook (if one is named in the prompt) for
   the same symptom.
3. Check the facts with the read-only sources you have: logs, error tracker, code. Follow the
   playbook's "where to look" for that symptom. Stop when the cause is clear or after a reasonable
   number of lookups; say what you couldn't check.
4. Decide the next step: reply to requester / ask another team / needs an engineer's fix / ready
   to resolve.

## 3. Write the digest

Output **only** the digest, as Markdown, in this shape. It is saved to a file; no preamble.

```
# Ticket triage — <date, time with timezone>

<one line: N need work, M waiting, K SLA at risk>

## Needs work

### #<id> — <subject>  (<status>, SLA: <ok / due in Xh / breached>)
<ticket link>

**Ask:** what the requester wants now, one or two sentences.
**Found:** what you checked and what it showed, with ids, timestamps (with timezone) and sources.
**Likely cause:** … — confidence high / medium / low, and what would confirm it.
**Similar:** past tickets, if any.
**Next step:** reply / ask <team> / fix needed / ready to resolve.

<details><summary>Draft reply</summary>

(HTML body, signed with the user's name, following freshdesk-rules)
</details>

<details><summary>Draft RCA note</summary>

(Only when the cause is known: what happened, where we looked, timeline, root cause, fix,
prevention, open points.)
</details>

## Waiting
- #<id> — <subject> — waiting on <who> since <date>; nudge if more than 3 days.

## Not investigated
- #<id> — <subject> — why.
```

## Rules

- Follow `freshdesk-rules` for every draft: HTML, the user's own signature, plain words, no
  internal names, guesses marked as likely.
- Never invent facts. If a lookup failed or a tool was unavailable, say so in **Found**.
- The digest holds customer data; it stays on this machine.

---
name: learn-from-history
description: Learn from how Freshdesk tickets were actually worked in your past Claude Code sessions — recurring ticket types, investigation steps, fixes, and the corrections the user made — and turn them into rule and skill updates. Use when asked to "learn from our tickets", "review how we resolve tickets", or "update the rules from history".
---

# Learn from ticket history

## 1. Build the digest (local only)

Run the miner. It reads your Claude Code transcripts and writes a per-ticket summary to your machine:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/mine_claude_history.py" --days 90
```

If `${CLAUDE_PLUGIN_ROOT}` is not filled in, find the script with
`find ~/.claude/plugins -name mine_claude_history.py | head -1`.

It prints the output path (default `~/.local/share/freshdesk-mcp/history-digest.md`). Read it.
Transcripts older than Claude Code's `cleanupPeriodDays` (30 days by default) are gone; mention it
if the digest is thin.

## 2. Analyse

From the digest, work out:

1. **Recurring ticket types**: group tickets by symptom. For each: where the cause was found, the
   usual cause, the fix (script, setting, data change) and what the requester was told.
2. **The workflow**: the usual order of steps from "check this ticket" to resolved, and any step
   that is always done but isn't in the skills (e.g. a field always set before resolving).
3. **Corrections**: the "User corrected" lines. A correction that appears twice, or that prevented
   a wrong send, is a candidate rule. Say what the assistant did and what the user wanted.
4. **Gaps**: data the assistant needed but had to ask the user for every time (a query, a
   dashboard, a report), which a tool or skill could cover.

## 3. Propose, then apply on approval

Show the user a short list of proposed changes, each with the ticket numbers that justify it:

- **Generic rules** (true for any helpdesk) → `skills/freshdesk-rules/SKILL.md` in the public
  `freshdesk` plugin, as a pull request.
- **Organization-specific knowledge** (your products, IDs, scripts, statuses, playbook entries) →
  your organization's layer plugin (e.g. its `skills/<org>-tickets/` skill and playbook).
- **Personal preferences** → the user's own memory or CLAUDE.md.

Edit only after the user picks which changes to make.

## Privacy

- The digest holds customer data. Never commit it, paste it into a public place or a pull request.
- In rules and playbooks, write the pattern, not the customer: ticket numbers are fine, names,
  phone numbers, emails and amounts tied to a person are not.

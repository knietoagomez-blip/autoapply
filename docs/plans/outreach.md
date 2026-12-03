# Outreach (planned, not built)

Status: skeleton only (Dec 3, 2026). `outreach.py` holds the data shape; nothing searches, drafts or sends.

## Goal
For firms the user applied to, find people who work there, help write a short cold email, and track who was
written to, follow-ups and replies, next to the application.

## What exists
- Firms screen contacts (name, role, how met) with a follow-up date per contact. Follow-ups show on the Calendar.
- Contact count badge next to each application (Applications and Overview).
- `outreach.py`: `profiles/<name>/outreach.json` record shape, `from_firm_contacts()`, and `find_people()`,
  `write_draft()`, `send()` that raise `NotBuilt`.

## Open decisions (for Ken)
1. Where people come from: typed in by hand, a contacts CSV, or a data provider the user signs up for.
   No LinkedIn scraping.
2. Sending: from the user's own Gmail (needs a send scope, today's Gmail use is read-only) or copy to clipboard.
3. Approval: every email shown on a card and sent only after the user presses Send.
4. Limits: daily cap and a gap between emails, like LinkedIn pacing.

## Rules when it is built
- Never send during an apply run, never without the user's approval of that exact email.
- Found addresses stay on this computer (profile folder, git-ignored), never in support reports.
- Follow each source's terms.

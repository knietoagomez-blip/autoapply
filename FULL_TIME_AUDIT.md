# Full-time application forms: audit (Phase 4)

Full-time and rotational jobs stay **manual**. With `require_approval` on, `approval.MANUAL_KINDS` (full_time, rotational, unknown) blocks them from auto-apply. Nothing below changes that. These notes list what has to be true before anyone turns it on.

## Changed in PR #18
- `apply.py` passes the row's `job_kind` to the form filler as `profile["_job_kind"]`.
- In generic.py, the "type of employment" checkboxes now follow it:
  - full_time and rotational tick Full-time, Permanent or Regular.
  - part_time ticks Part-time.
  - off_cycle ticks Intern, Co-op or Temporary.
  - No job_kind keeps the old answer, Summer or Intern. Existing runs don't change.
  - A rule in the profile's `checkbox_answers` still wins.
- Tests: `test_job_kind.py` (5 tests on a mock form).

## Internship assumptions still in the code (not changed)
| Where | What it assumes | Risk on a full-time form |
|---|---|---|
| workday.py `rules_for`: "currently enrolled" -> Yes | still a student | Usually still true for a new grad applying in senior year. Fine. |
| workday.py: graduation year/month, "completing bachelor" -> grad_status | graduates in a later spring | Fine, comes from the profile. |
| workday.py: "previously applied/interned" -> No | first contact with the firm | Wrong if she interned there. That's a profile answer, not a job-kind issue. |
| generic.py `job_hours`: "hours available" -> Mon-Fri 8 to 5 | a 40-hour week | Fine for full-time. |
| generic.py: missing start date -> this month | only for resume roles | Not the job start date. Fine. |
| Desired start date / "available from" questions | none yet | A full-time form asks for a start like "July 2028". There's no profile key for it yet (`available_from` is in the CLAUDE.md "Next up" list). Pauses today. |
| Desired salary | none | Full-time forms often require it. No answer yet, so it pauses. Needs a profile key and a human decision. |
| Relocation and location ranking | relocate key only | Same for both kinds. |

**workday.py belongs to another thread.** These items are flagged for the Workday owner and not edited here.

## Before full-time goes automatic
1. Add profile keys for `available_from` (full-time start) and an optional `desired_salary`. Pause when they're empty.
2. Run one real full-time form on each ATS (Workday, Oracle, Phenom, iCIMS) up to the review page, without submitting.
3. Only then take full_time out of `MANUAL_KINDS`, behind a setting that's off by default.

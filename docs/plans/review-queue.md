# R20 Batch review queue (plan, waiting for Kenny's OK)

Status: plan only. No code until Kenny approves this file (Round 2 handoff, R20 spec gate).

## Goal
Today a batch run stops at every review page and waits until the person checks it. With 10 jobs that means 10 waits spread over the whole run, and the person has to stay near the computer the entire time.

`--queue N` fills up to N applications to their review page first, each in its own tab, without stopping between them. Then it walks the tabs one by one so the person checks them back to back. HandsOff still never clicks Submit.

## What the person sees
1. Applications > Apply to the next N, with a new "Fill first, review after" switch (web), or `python apply.py --yes --queue 5` (CLI).
2. Filling: Live run shows "Filling 3 of 5". Pauses that need the person right away still happen at once: CAPTCHA, emailed code, required fields HandsOff can't answer, sign-in, always-pause questions (R1). Only the review pause is held back.
3. Review pass: "Review 1 of 4 ready". The tab is brought to the front, the usual pause card shows, with the What I filled sheet and the live picture (R24) for that tab. Continue moves to the next tab. "I submitted it" marks only that tab's row.
4. End: the normal run summary (R7 summary card), plus "2 not reached" when the run was stopped early.

## Rules
- `--queue` absent: byte-for-byte the same behavior as today. Every existing test stays green unchanged.
- N is 1 to 10 (default 5 in the web switch). Tabs use memory, and review pages can time out, so there is a hard cap of 10.
- Workday rows are never queued. They run the normal way, in place, when the loop reaches them. Workday is Jeremy's code, and its sessions are strict about tabs.
- Easy Apply rows: unchanged (they are already manual).
- A queued job that ends anywhere other than a review page (error, closed, assessment, manual) gets its status at once, like today, and its tab is closed. Only real review pages wait in the queue.
- Pacing (R6, R7): counted when each job starts filling, as today. A quiet-hours or cap stop ends the filling part and goes straight to the review pass for the tabs already filled.
- A review page that has expired by the time it's reviewed: the tab is reloaded once. If the form is gone, the row becomes `retry_later` with the note "review page expired while queued". It is never left as `reviewed`.
- HandsOff closing mid-queue (SIGTERM): rows not yet reviewed keep their status (`new` / `retry_later`) with the note "queued, not reviewed when HandsOff closed <date>". Nothing is marked reviewed that the person didn't see.
- One run per person, as today. The queue lives in that one browser profile.

## Design

### apply.py
- New flag `--queue N` (with `--yes` only; refused with `--auto-submit`, so a queue can never submit).
- Batch loop: each queued job opens in a new tab (`ctx.new_page()`), instead of reusing `ctx.pages[0]`. The cleanup at the end of each job (`for extra in ctx.pages[1:]: extra.close()`) becomes "close every tab except the queue's tabs and the home tab".
- Generic jobs call `apply_generic(work, profile, False, job=job, queue=True)`. When the filler reaches a review page it returns the sentinel `"queued"` without pausing. apply.py appends `(job, tab, filled snapshot)` to the queue and moves on.
- When the queue is full (N), or the rows run out, or pacing stops the filling: the review pass. For each entry, `tab.bring_to_front()`, write that tab's What I filled sheet and live picture, call the existing review pause (`generic.pause` with the review message). After it returns, the result is decided as today: `reviewed`, or `submitted` from a confirmation or "I submitted it", via `set_result`.
- A full queue then empties and filling starts again, until the rows run out. So `--queue 5` over 12 rows is fill 5, review 5, fill 5, review 5, fill 2, review 2.

### generic.py
- `apply_generic(..., queue=False)`. At the review point (the `if submit and not nxt` branch, `auto_submit` false), when `queue` is set: `progress.emit("review")`, `filled.save(...)`, return `"queued"` instead of `pause(...)`.
- `pause()` and every other pause are untouched.
- One helper, `review_pause(page, done)`, holds the message text used today, so the queue's review pass and the normal path print the same words.

### filled.py
- Per-tab sheets: `filled_fields/<n>.json` plus `filled_fields/index.json` (`[{n, url, firm, title, state}]`). git-ignored, and never in a support report (support.py's list doesn't include the folder: test it).
- The old `filled_fields.json` is still written for the current tab at each pause, so the R-era page and the report code keep working unchanged.
- `filled.start()` (reset) is called per job, as today. The queue copies the finished sheet to `<n>.json` when the job is queued.

### manual_submit.py
- Today `start_job(context)` snapshots the confirmations open when a job starts, and `after_pause` checks every tab. With a queue, a confirmation in tab 2 must not count for tab 1.
- New `start_job(context, page=None)`: with `page`, only that tab (and its frames) is checked after the pause. The snapshot also becomes per tab. Without `page`: unchanged.
- The review pass calls `start_job(ctx, tab)` before each review pause.

### web.py and the page
- `/api/run` apply: an optional `queue` number (1 to 10), passed as `--queue N`. Validation like `limit`.
- Progress: `progress.emit("queue", page=k, total=N)` for "Filling k of N" and `progress.emit("review", page=k, total=M)` for "Review k of M". The R23 strip already shows page/total. runconsole.js gets a `queue` label.
- New `webapp/app/queue.js/.css`: the "Fill first, review after" switch in the `apps-actions` slot beside the apply button (per browser, `aa_queue` localStorage, default off), and a small "Queued: Firm A, Firm B..." list in the `run-pause` slot. Reads `/api/filled/queue` (the index), a webext route.
- index.html: only the two new file tags at the end of its lists.

## Merge conflicts
R20 goes last in the Claude lane (after R6, R7, R23, R24, which are all in apply.py and the run screen). It will be built on main after those merge, so it starts from their code. Codex has no task in apply.py, filled.py or manual_submit.py this round. Shared files (webext.py ROUTES, index.html file lists, .gitignore, docs) are append-only as usual.

## Tests
- `test_review_queue.py` (mocks, fake stdin, the HANDSOFF_TEST_* stand-ins where needed):
  - `--queue 3` on 3 review mocks: 3 tabs reach review with zero pauses, then 3 review pauses in order, 3 rows `reviewed`.
  - "I submitted it" on tab 2: only row 2 `submitted`.
  - A confirmation page opened in tab 2 while tab 1 is reviewed: row 1 stays `reviewed`.
  - A CAPTCHA mock during filling pauses at once (not held back).
  - A Workday row in the middle runs the normal way and isn't queued.
  - An error page and a closed posting get their status at once, and their tabs are closed.
  - An expired review page (the mock removes the form): `retry_later` with the note.
  - Quiet hours hit mid-fill: goes straight to the review pass.
  - SIGTERM during the review pass: unreviewed rows keep their status, with the note.
  - `--queue` with `--auto-submit`: refused.
  - No `--queue`: the existing apply tests are unchanged (test_manual_submit, test_approval, test_clean_quit, test_progress, test_pacing).
- `test_web_queue.py`: the switch sends `queue`, the strip shows "Filling 2 of 3" and "Review 1 of 3", and the queued list shows the firms.
- `test_support.py`: `filled_fields/` is never in a report.

## PRs
Two PRs, so each one is small enough to review:
- **R20a, the backend:** apply.py, generic.py, filled.py, manual_submit.py, test_review_queue.py, CLI only.
- **R20b, the web part:** web.py, the queue.js/.css files, runconsole label, test_web_queue.py, docs (START_HERE section, CLAUDE.md rows).

## Questions for Kenny (defaults used if no answer)
1. Default queue size in the web switch: **5** (cap 10).
2. Expired review pages become **retry_later** (rather than `error`).
3. The switch is **off by default**, opt-in per browser.

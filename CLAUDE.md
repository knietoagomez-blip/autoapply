# HandsOff: context for Claude Code

Read this first. It replaces a long chat where the system was built.

## Name
The app is **HandsOff** (renamed from AutoApply, Nov 27, 2026). Use HandsOff in every user-facing text. Unchanged on purpose: the repo and folder name `autoapply`, Python module names, the `AUTOAPPLY_PROFILE` / `AUTOAPPLY_PORT` environment variables and the `data-autoapply-*` page markers in generic.py. Icon artwork: mac/icon-source.png; `python mac/make_icon.py` rebuilds mac/HandsOff.icns, mac/icon.png and webapp/favicon.png.

## What this is
A Python + Playwright system that finds **Summer 2027 paid front-office / middle-office finance internships** (IB, S&T, PE, corp dev, banks, AM, credit...) and fills out the applications automatically. Built by Kenny (owner, finance student at Rutgers) for his girlfriend, who will be the real user. Kenny tests on his own Mac with his own profile.

## HARD RULES
1. **Never submit applications while testing.** The script stops at every review page; the human presses Enter to move on without submitting. Never use `--auto-submit` unless the user explicitly asks.
2. **Never commit secrets.** profiles/, secrets.env, profile.yaml, accounts.json, browser-profile/, PDFs, tracker files, run.log, debug_fields.json are in .gitignore. Check `git status` before every commit.
3. CAPTCHAs are solved by the human. Don't try to bypass them or bot checks.
4. Never type passwords for the user; they go in secrets.env.
5. Kenny's style: short, direct answers, no filler, no em dashes.

## How to run
```
cd ~/Desktop/autoapply && source venv/bin/activate
python new_profile.py NAME              # new person (or: kenny --from-root to migrate old root files)
python find_jobs.py [--profile NAME|all] # LinkedIn search via Apify -> new rows in that person's tracker.csv
python find_jobs.py --estimate           # show the searches and the most they can cost, call nothing
python apply.py --yes                   # apply to 'new' rows (--limit N, --retry for retry_later rows)
python apply.py --yes "JOB_URL"         # one job (LinkedIn or company link); several URLs ok
python web.py                           # local web app at http://127.0.0.1:8765 (wraps the commands above)
python tracker_review.py [--profile NAME] [--confirmed applied.csv] [--apply]  # tracker cleanup, dry run unless --apply
python import_tracker.py SHEET.csv|.xlsx [--profile NAME] [--set "Status=skip"] [--apply]  # add jobs already applied to from her own sheet, dry run unless --apply
```
**Web app (web.py + webapp/index.html):** T25: `start.command` / `start.bat` launch it; `setup_problems()` warns at start about a missing venv or package; the live log reconnects with `since=` the events already seen (backoff, and again on wake); the Applications table draws 150 rows at a time (Show more). stdlib HTTP server bound to 127.0.0.1, Host check + per-start token on every API call. Starts find_jobs.py / apply.py --yes --profile NAME as subprocesses (never --auto-submit), reads their output byte by byte, and turns an unterminated "press Enter" prompt into a pause event (kind from the message: captcha, review, code, fields, linkedin, other). The page's Continue writes "\n" to stdin; LinkedIn "Skip" writes "s\n". Live log via Server-Sent Events. web.py must NOT import paths.py/tracker.py (paths picks one person at import), so it has its own CSV helpers and runs the rule tester in a child process. Tracker status edits are refused while that person has a run going (apply.py rewrites the whole CSV). profile.yaml saves are validated (YAML + regex) and back up to profile.yaml.bak.
**Profiles (multi-person):** each applicant has `profiles/<name>/` (profile.yaml, secrets.env, tracker.csv, accounts.json, browser-profile/, resume/transcript, run.log, debug_fields.json, optional firms.yaml). `paths.py` picks the person from `--profile NAME` / `AUTOAPPLY_PROFILE` at import (one folder = default; no profiles/ = old root layout) and every module reads paths from `paths.ACTIVE`. Root secrets.env = shared keys only; PERSONAL_KEYS (EMAIL_*, WORKDAY_PASSWORD) come only from the person's secrets.env. `find_jobs.py --profile all` searches once per distinct firms.yaml and adds rows to each tracker. `new_profile.py NAME [--from-root]` sets up / migrates. Read debug files from `profiles/<name>/debug_fields.json`.
Only one run per person at a time (same browser-profile/ = "profile already in use"). Different people can run in parallel.

## Files
| File | Job |
|---|---|
| find_jobs.py | Discovery: Apify actor `valig/linkedin-jobs-scraper` (search_queries in firms.yaml), Workday JSON API, Greenhouse, Lever, Firecrawl careers pages. `keep()` requires "2027" + summer/intern, then classify. |
| classify.py | FRONT / MIDDLE / EXCLUDE regex (excludes Associate, MBA, full-time, unpaid). |
| tracker.py / tracker.csv | Columns: firm, desk, title, location, posted, url, status, notes, found. Statuses live in one list, `csvstore.STATUSES` (apply.py, web.py, tracker_review.py read it; test_status_list.py checks code and docs): new, reviewed, submitted, submitted? (she probably pressed Submit), check (Submit clicked, no confirmation), manual, skipped, error, retry_later, plus review and ineligible when require_approval is on. Optional person-owned columns `interviewing` ("yes"/blank, a flag, not a status) and `my_notes` (free text), set only by the web app's /api/annotate; every other save copies them from disk (csvstore.USER_COLS) so a run can't undo them. `notes` stays the machine/run notes. |
| apply.py | Main loop. LinkedIn: clicks Apply, handles "share profile" dialog, watches tabs until a non-LinkedIn tab opens (`is_linkedin()` checks the HOST only, because company URLs carry utm_source=linkedin.com). `follow_apply()` clears cookies, opens the company's Apply link. Routes Workday -> workday.py, everything else -> generic.py. Auto-accepts JS alert/confirm dialogs. Tees output to run.log. |
| workday.py | Workday-specific flow (automation-id selectors), plus shared helpers: `rules_for(profile)` (the built-in answer rules, ORDER MATTERS, first regex match wins), `answer_for`, `fill_radios` (RADIO_JS groups radios by fieldset or by name), `ask_human`. |
| generic.py | Universal form filler (Phenom, Oracle Recruiting Cloud, iCIMS, others). See below. |
| profile_fields.py | Optional profile keys (T5): middle_name, pronouns, class_year, minor, honors, coursework, sat_score, act_score, skills, locations_ranked, available_from, citizenship_status. Blank = unused. `text_field()` for text boxes (after TEXT_FIELDS), `rules()` for dropdowns/radios; generic.rules_for() = workday.rules_for() + these, last. workday.run_steps adds them the same way, and workday.fill_extra_text() fills the text boxes by each box's own label (middle name stays with fill_names). |
| essays.py | Saved essay answers (T6). `essays:` in profile.yaml: `keywords` (all must appear; most keywords wins) or `match` regex, `answer`, optional `short`. Cut to maxlength / "N words" / "N characters" (label or the counter next to the box), at a sentence end. generic.fill_textareas uses it after text_answers and the built-ins; with essays set, an unmatched essay-looking box is held and fill_all pauses once per step (essays.ask_held). No essays = no change. |
| richtext.py | T22: rich-text editors (contenteditable: Quill, Draft.js, ProseMirror; TinyMCE / CKEditor iframes) get `generic.rich_answer` (text_answers, work history, essays; unmatched essay held), filled after fill_textareas; filled editors kept. Multi-value boxes: label -> list key (`MULTI_FIELDS`: skills, languages, locations_ranked, coursework). react-select isMulti = one pick per value in fill_react_selects; "type and press Enter" tag boxes (tag/chip/token widget class or "press Enter" hint) = fill_tag_inputs before fill_text, stops if a value doesn't become a tag. Mock: mocks/rich_tags.html (built from rich_tags.jsx). |
| firm_limits.py | Per-firm application caps (T21). `firm_limits: {"Firm": N}` in profile.yaml; firm names normalized (case, punctuation, Inc/LLC/& Co) and matched by prefix; sent = submitted / submitted? / check / interviewing. apply.py skips over-limit jobs in batch/retry runs (status skipped, reason in notes), only warns for URLs passed on the command line. Empty = no change. |
| file_limits.py | Upload limits (T15). Reads the input's `accept` and its own section's words ("PDF only", "Accepted formats: DOC, DOCX", "max 1MB"); picks the first of <kind>_path, <kind>_alt_paths that fits. None fits: box left empty, kind marked done, one pause per step (file_limits.ask_held in fill_all). No limits shown = upload as before. |
| stdin_peek.py | T4: `line_ready()` / `skip_typed()` check for a typed line without blocking: select on Mac/Linux, msvcrt.kbhit (console) or PeekNamedPipe (web app pipe) on Windows; any error = False. Used by apply.py's LinkedIn wait loop (s + Enter to skip). |
| assessments.py | T18: post-submit assessments. An assessment site (HireVue, Pymetrics, SHL, Codility, HackerRank...) or a "Start assessment" page with no fields ends the run as `manual:assessment (X)`. A confirmation page that mentions one = `submitted:assessment next (X)`. Used by generic.apply_generic. |
| dates.py | T11: date fields. `<input type=date/month>`, text boxes whose placeholder shows a format (MM/DD/YYYY, MM/YYYY...), and Month / Day / Year dropdown groups. Only graduation date (grad_month + grad_year) and internship start / availability (available_from); the field's own label decides (date of birth etc. never filled), else its fieldset legend. Called in fill_all after fill_years. Calendar-only popups not handled. |
| experience.py | T12: work history outside Workday. On a page with Job title + Company boxes, clicks "Add another" / "Add experience" (a bare "Add another" only under a Work Experience / Employment heading) until there is one entry per `experience:` job, then fills entry N with job N (title, company, location, from/to in the box's format, current checkbox, description). Filled boxes are kept. Called first in the text part of fill_all. |
| codes.py | Reads email verification codes, and (T13) verification links (`fetch_link` / `extract_link`: anchor text like Verify / Confirm / Activate, else verify/confirm/token in the URL; unsubscribe/privacy skipped) from Gmail over IMAP (read-only, app password in secrets.env). generic.py opens the link when a page says "check your email / we sent a verification link" (once per application, else pauses). |
| envfile.py | Loads secrets.env into env vars (file wins). |
| paths.py | Active profile + every per-person file path (`paths.ACTIVE.tracker/.accounts/.browser/.run_log/.debug/.firms`, `load_profile()` resolves resume paths against the profile folder, `load_secrets()`). |
| updater.py | Auto-update (stdlib only). web.py's main() calls `update()` before serving (all launchers go through web.py): fetch origin main (25 s timeout, no prompts), fast-forward only, pip install -r requirements.txt only if it changed (+ playwright install chromium if the playwright line changed; install fails or no venv = `git reset --keep` back). Skips with a plain message: not its own git top folder, branch != main, changed tracked files, local commits, no network / no sign-in. On update web.py re-execs itself (HANDSOFF_UPDATED / HANDSOFF_UPDATE_NOTE env, Windows: child process). Background check every 30 min -> /api/update banner; POST /api/update (refused during a run) updates, shuts the server down and re-execs on the same port; the page polls / and reloads. HANDSOFF_NO_UPDATE=1 turns it off. test_updater.py. |
| web.py, webapp/index.html, webapp/favicon.png, webapp/fonts/ | Local web app (tab icon served at /favicon.png). Wordmark: Montserrat ExtraBold bundled at webapp/fonts/montserrat-800.woff2 (served at /fonts/, works offline), "Off" in coral, with the cloud logo beside it (two alpha masks cut from mac/icon-source.png and inlined in index.html as data: URLs by `python mac/make_logo.py`, painted with CSS mask so the colors follow the theme). Overview headline rotates through 10 lines every 10 s (HEADLINES in index.html); a person whose profile folder or first_name is Melanie also gets the single MELANIE_LINES easter egg: "Hey babe, you got this." Look: translucent buttons/cards (backdrop-filter, solid fallback), CSS-only hover/press motion, entrance animation only when the screen or person changes (`#view.enter`), changed counts bump; all off under prefers-reduced-motion. Sidebar: Overview (stat cards, recent jobs, Up next / needs-you card, good fits), Applications (full tracker, bulk apply, per-row status menu), Discover jobs (find_jobs + new rows), Live run (needs-you cards, log), Profile & answers. Person switcher at the bottom of the sidebar. UI labels: new=To apply, reviewed=At review, manual/retry_later/error=Needs a hand. |
| importer.py, import_tracker.py | Import a person's own spreadsheet (.csv/.xlsx, stdlib xlsx reader). Guesses columns from headers, maps each status value to submitted / interviewing / skip (rejected, ghosted... skipped; unknown words added but flagged). Jobs already in the tracker (dedupe.match) are updated, not duplicated; a skipped job still unsent in the tracker becomes skipped. No link = url `import:<hash>`; a link shared by several jobs gets `#import-<hash>`. Web: Applications > Import my sheet (preview, column/status pickers, refused during runs, keeps tracker.before-import-*.csv). |
| install_mac_app.command, mac/ | Mac launcher, stopgap until T28. Builds `~/Applications/HandsOff.app` (Info.plist, mac/HandsOff.icns, mac/launcher.sh as the executable, repo_path file); removes an old AutoApply.app it finds there or in ~/Applications; clears the quarantine flag and ad-hoc signs it for Gatekeeper. The app opens the page if port 8765 answers, else `open -a Terminal start.command`. mac/make_icon.py redraws the icon (Pillow). test_mac_app.py. |
| new_profile.py | Creates profiles/<name>/ from templates (chmod 700), or `--from-root` moves the old root files in and splits secrets.env. |
| profile.yaml | The applicant's answers. `answers:` = dropdown/radio rules, `text_answers:` = text boxes, `checkbox_answers:` optional. profile.example.yaml = blank template for her. |
| firms.yaml | Search settings + optional firm list. |
| firms.watchlist.yaml, ATS_MAP.md | 27 verified Workday/Greenhouse/Lever boards to copy into a person's firms.yaml, and which job system the other employers use. Not loaded by default. |
| FULL_TIME_AUDIT.md | Internship assumptions in the form fillers. Full-time jobs stay manual (approval.MANUAL_KINDS). |
| START_HERE.md | User guide (commands, every profile field, GitHub sharing). |
| QUESTION_BANK.md | Brainstorm of questions forms may ask + 34 ways a run could break. Roadmap. |

### generic.py main loop (`apply_generic`, up to 15 rounds)
wait_until_stable -> if the form is in an iframe (EMBED_HOSTS: iCIMS, Taleo, SuccessFactors, Jobvite...) wrap it in `FramePage` (frame for DOM calls, real page for keyboard/file chooser) -> CAPTCHA check -> pick phone country code -> "too many attempts" => retry_later -> "Get/Send code" button -> code page (Gmail) -> `fill_all` twice -> Submit with no Next = review page, pause -> no Next: click Apply again / wait up to 15s for the page to change -> click Next, verify the page signature changed and error count didn't rise, else pause.

`fill_all` order: cookie banner (accept; known OneTrust/TrustArc/Cookiebot ids first), fix bad prefills, uploads (resume/transcript/cover; each kind once, skips "import profile" boxes), React dropdowns (`fill_react_selects`: Greenhouse job-boards and other react-select boxes; opens the list and clicks the closest option, types a short search only when it isn't shown; "chosen" = single-value box, since the input stays empty; isMulti boxes get one pick per list value, T22), tag boxes (T22), text fields (TEXT_FIELDS regex -> profile keys; school/major only from short labels, so visa questions mentioning "university" aren't the School box; "full mailing address" built from address fields), education start/end year number boxes (`fill_years`: grad_year, school_start or grad_year - 4), selects, textareas (rich-text editors right after, T22) (job hours from job description, "see attached resume" for work history), radios, pill/choice buttons, checkbox groups (employment type -> Summer/Internship, days available -> all), terms checkboxes (only if accept_terms), "currently work here", missing start dates, agree popups.

`pause()` writes **debug_fields.json** (url, buttons, every field with label/value/options) then waits for Enter. When the user says "check debug", read that file, build a mock HTML of the page, fix generic.py, re-test.

## Testing workflow that works
- Build a small mock HTML of the problem page, run the function against it with Playwright, then re-run older mocks to catch regressions.
- After editing a file, check no `def` went missing vs the previous version (an earlier edit deleted functions by accident).
- Use Firecrawl (`rawHtml`) to fetch a real page's markup and copy its exact structure into a mock.

## Status (Nov 27, 2026)
- Working end to end to the review page: Truist (Phenom), Cantor Fitzgerald (Oracle), Commerce Bank (Phenom, with emailed one-time password), Santander (Workday), Secretariat (Greenhouse, also run from the web app).
- BDO: retry_later (Oracle "too many code attempts"). Run `--retry`.
- Charles Schwab (iCIMS): login page fills inside the iframe. **Later iCIMS pages untested** (Jeremy).
- Workday: Hyperion still to test (Jeremy). WORKDAY_PASSWORD must be set in the person's secrets.env.
- CI: `.github/workflows/tests.yml` runs every `test_*.py` headless on each PR and push to main (about 20 minutes). Keep it green; add a test with each fix.

## Next up
The roadmap is GitHub issue #3 ("Roadmap"), task IDs T1 to T33. Jeremy owns workday.py (T1, T2, T7, T30, T34); check with him before editing it.
1. From QUESTION_BANK.md: date pickers, "add another" outside Workday, verification by email LINK, file size limits.

## Setting someone up
Each person's answers stay in their own `profiles/<name>/` on their machine, never in the repo. `python new_profile.py <name>` (or `kenny --from-root` to migrate old root files), fill profile.yaml + secrets.env, add resume/transcript, run `find_jobs.py --profile <name>`.

## Firecrawl in Claude Code
`.mcp.json` in this folder adds the Firecrawl tools to Claude Code. It reads the key from the `FIRECRAWL_API_KEY` environment variable (not from secrets.env), so the key never goes to GitHub. Use it to grab a real page's HTML when a new site breaks.

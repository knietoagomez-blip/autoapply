# AutoApply: context for Claude Code

Read this first. It replaces a long chat where the system was built.

## What this is
A Python + Playwright system that finds **Summer 2027 paid front-office / middle-office finance internships** (IB, S&T, PE, corp dev, banks, AM, credit...) and fills out the applications automatically. Built by Kenny (owner, finance student at Rutgers) for his girlfriend, who will be the real user. Kenny tests on his own Mac with his own profile.

## HARD RULES
1. **Never submit applications while testing.** The script stops at every review page; the human presses Enter to move on without submitting. Never use `--auto-submit` unless the user explicitly asks.
2. **Never commit secrets.** secrets.env, profile.yaml, accounts.json, browser-profile/, PDFs, tracker files, run.log, debug_fields.json are in .gitignore. Check `git status` before every commit.
3. CAPTCHAs are solved by the human. Don't try to bypass them or bot checks.
4. Never type passwords for the user; they go in secrets.env.
5. Kenny's style: short, direct answers, no filler, no em dashes.

## How to run
```
cd ~/Desktop/autoapply && source venv/bin/activate
python find_jobs.py                     # LinkedIn search via Apify -> new rows in tracker.csv
python apply.py --yes                   # apply to 'new' rows (--limit N, --retry for retry_later rows)
python apply.py --yes "JOB_URL"         # one job (LinkedIn or company link)
```
Only one run at a time: two runs share `browser-profile/` and Chrome refuses ("profile already in use"). Multi-window support (one profile per window) is a wanted future feature.

## Files
| File | Job |
|---|---|
| find_jobs.py | Discovery: Apify actor `valig/linkedin-jobs-scraper` (search_queries in firms.yaml), Workday JSON API, Greenhouse, Lever, Firecrawl careers pages. `keep()` requires "2027" + summer/intern, then classify. |
| classify.py | FRONT / MIDDLE / EXCLUDE regex (excludes Associate, MBA, full-time, unpaid). |
| tracker.py / tracker.csv | Columns: firm, desk, title, location, posted, url, status, notes, found. Status: new, reviewed, submitted, manual, skipped, error, retry_later. |
| apply.py | Main loop. LinkedIn: clicks Apply, handles "share profile" dialog, watches tabs until a non-LinkedIn tab opens (`is_linkedin()` checks the HOST only, because company URLs carry utm_source=linkedin.com). `follow_apply()` clears cookies, opens the company's Apply link. Routes Workday -> workday.py, everything else -> generic.py. Auto-accepts JS alert/confirm dialogs. Tees output to run.log. |
| workday.py | Workday-specific flow (automation-id selectors), plus shared helpers: `rules_for(profile)` (the built-in answer rules, ORDER MATTERS, first regex match wins), `answer_for`, `fill_radios` (RADIO_JS groups radios by fieldset or by name), `ask_human`. |
| generic.py | Universal form filler (Phenom, Oracle Recruiting Cloud, iCIMS, others). See below. |
| codes.py | Reads email verification codes from Gmail over IMAP (read-only, app password in secrets.env). |
| envfile.py | Loads secrets.env into env vars (file wins). |
| profile.yaml | The applicant's answers. `answers:` = dropdown/radio rules, `text_answers:` = text boxes, `checkbox_answers:` optional. profile.example.yaml = blank template for her. |
| firms.yaml | Search settings + optional firm list. |
| START_HERE.md | User guide (commands, every profile field, GitHub sharing). |
| QUESTION_BANK.md | Brainstorm of questions forms may ask + 34 ways a run could break. Roadmap. |

### generic.py main loop (`apply_generic`, up to 15 rounds)
wait_until_stable -> if the form is in an iframe (EMBED_HOSTS: iCIMS, Taleo, SuccessFactors, Jobvite...) wrap it in `FramePage` (frame for DOM calls, real page for keyboard/file chooser) -> CAPTCHA check -> pick phone country code -> "too many attempts" => retry_later -> "Get/Send code" button -> code page (Gmail) -> `fill_all` twice -> Submit with no Next = review page, pause -> no Next: click Apply again / wait up to 15s for the page to change -> click Next, verify the page signature changed and error count didn't rise, else pause.

`fill_all` order: cookie banner (accept; known OneTrust/TrustArc/Cookiebot ids first), fix bad prefills, uploads (resume/transcript/cover; each kind once, skips "import profile" boxes), text fields (TEXT_FIELDS regex -> profile keys), selects, textareas (job hours from job description, "see attached resume" for work history), radios, pill/choice buttons, checkbox groups (employment type -> Summer/Internship, days available -> all), terms checkboxes (only if accept_terms), "currently work here", missing start dates, agree popups.

`pause()` writes **debug_fields.json** (url, buttons, every field with label/value/options) then waits for Enter. When the user says "check debug", read that file, build a mock HTML of the page, fix generic.py, re-test.

## Testing workflow that works
- Build a small mock HTML of the problem page, run the function against it with Playwright, then re-run older mocks to catch regressions.
- After editing a file, check no `def` went missing vs the previous version (an earlier edit deleted functions by accident).
- Use Firecrawl (`rawHtml`) to fetch a real page's markup and copy its exact structure into a mock.

## Status (Nov 2026)
- Working end to end to the review page: Truist (Phenom), Cantor Fitzgerald (Oracle), Commerce Bank (Phenom, with emailed one-time password).
- BDO: retry_later (Oracle "too many code attempts"). Run `--retry`.
- Charles Schwab (iCIMS, LinkedIn job 4488581359): login page now fills inside the iframe (email, country code dropdown, phone, "I Acknowledge"). **Later iCIMS pages untested.**
- No real Workday job tested end to end yet. WORKDAY_PASSWORD must be set in secrets.env.
- 184 'new' rows in tracker.csv.

## Next up
1. Finish Schwab/iCIMS, then test a real Workday job.
2. Apply the girlfriend's answers from the "AutoApply Answer Sheet" doc into profile.yaml (new keys: middle_name, pronouns, class_year, school_start, minor, honors, coursework, sat/act, languages, skills, locations_ranked, available_from, citizenship_status, essays...).
3. Essays: pre-written answers matched by keyword; pause when no match.
4. From QUESTION_BANK.md: date pickers, "add another education" sections, verification by email LINK, "already applied" pages, file size limits, multi-window runs.

## Handoff to her (later)
Her profile.yaml + secrets.env + resume/transcript; delete browser-profile/ and accounts.json; delete tracker.csv and rerun find_jobs.py.

## Firecrawl in Claude Code
`.mcp.json` in this folder adds the Firecrawl tools to Claude Code. It reads the key from the `FIRECRAWL_API_KEY` environment variable (not from secrets.env), so the key never goes to GitHub. Use it to grab a real page's HTML when a new site breaks.

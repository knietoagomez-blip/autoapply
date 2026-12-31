# HandsOff Mac app (retired)

This is the old HandsOff Mac app: Python and Playwright, runs on the user's computer, finds jobs and fills forms in a visible browser. **It was retired on December 31, 2026.** All new work happens in the `handsoff-cloud` repo (website and Chrome extension).

## If you are here from handsoff-cloud
- This repo is only for copying rules and test pages from. Don't change it: no updates, no bug fixes, unless Ken asks for one in his own chat message.
- Don't read the whole repo. `docs/port-from-app.md` in `handsoff-cloud` lists which file to open for what.
- For how a file works, search `docs/app-reference.md` for its name. It is long, so never load all of it.

## Hard rules, if Ken does ask for a change
1. Never submit an application while testing, and never use `--auto-submit` unless Ken asks for it.
2. Never commit secrets or anyone's data: `profiles/`, `secrets.env`, `profile.yaml`, `accounts.json`, `browser-profile/`, PDFs, tracker files, logs. This repo is public. Check `git status` before every commit.
3. CAPTCHAs are solved by the person. Never bypass one, or a bot check.
4. Never type a password for the user.
5. Short, direct answers. No em dashes. The name users see is HandsOff.

## Main files
| File | What it does |
| --- | --- |
| `generic.py` | Fills any form that isn't Workday |
| `workday.py`, `icims_auth.py` | Workday and iCIMS, including creating accounts |
| `answers.py`, `essays.py`, `dates.py`, `file_limits.py` | Answer, essay, date and upload rules |
| `codes.py` | Finds emailed verification codes |
| `apply.py`, `find_jobs.py`, `web.py` | Main loop, job search, local web app |
| `mocks/`, `test_*.py` | Practice pages and tests |

Tracker statuses (`csvstore.STATUSES`): new, reviewed, submitted, submitted?, check, manual, skipped, error, retry_later, plus review and ineligible.

Tests: `python test_<name>.py` for one file, `python tests/run_parallel.py -j 4` for everything.

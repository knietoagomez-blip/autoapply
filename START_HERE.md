# HandsOff: Master Guide

This guide covers the source checkout in `Desktop/autoapply` (the app used to be called AutoApply; the folder keeps its old name). The Mac beta app is a separate install with its own data folder.

---

## Mac beta app (no Terminal setup)

Download **HandsOff-macos-universal.dmg** for Apple silicon or Intel Macs from [GitHub Releases](https://github.com/knietoagomez-blip/handsoff-releases/releases/tag/beta). Open the disk image, drag HandsOff to Applications, then open it. On first launch, the app prepares Python, the required packages and Chromium, then opens the dashboard. This setup needs an internet connection and can take several minutes.

This is an unsigned beta. If macOS blocks it, open **System Settings > Privacy & Security**, scroll to **Security**, choose **Open Anyway** next to HandsOff, then confirm. If that option is not shown, open Applications, Control-click HandsOff, choose **Open**, then confirm.

The beta app stores profiles, trackers, resumes, credentials and browser sign-ins in `~/Library/Application Support/HandsOff/data`. A source checkout and the beta app do not share profiles or trackers. To copy data from an older source checkout, open the beta app and use the **Import old HandsOff data** card on Welcome or Overview. It can find `~/Desktop/autoapply` or `~/autoapply`, or scan another folder. The import copies selected profiles and leaves the old folder untouched.

## 1. Open the source checkout in the right place

```
cd ~/Desktop/autoapply
source venv/bin/activate
```

You know it worked when the prompt starts with `(venv)`. These Terminal commands are for Mac. On Windows, use Command Prompt in the source checkout and start HandsOff with `start.bat`; there is no native Windows app.

---

## 2. The commands

**Easiest: the web app.** Run `python web.py`. It opens HandsOff in your browser (http://127.0.0.1:8765) with a person switcher, the job list, a live view of each run, and the profile editor. When a run needs you (CAPTCHA, email code, review page) the page shows a "Needs you" card: do the step in Chrome, then press its button instead of Enter. Keep the Terminal window open while you use it. Everything below still works from Terminal too.
No Terminal needed: double-click `start.command` (Mac; the first time, right-click > Open) or `start.bat` (Windows). It activates the venv and starts the web app, and says what to install if the venv is missing. If a run drops its live log (Wi-Fi, laptop sleep), the page reconnects by itself and picks up where it stopped. Long job lists show 150 rows at a time, with a "Show more" button.

**Source checkout app icon on a Mac (Launchpad / Dock).** This optional launcher is for the source checkout, separate from the Mac beta app above. Once, double-click `install_mac_app.command` in this folder (the first time, right-click > Open > Open), or in Terminal run `bash install_mac_app.command`. It makes `HandsOff.app` in your Applications folder (`~/Applications`) with its own icon. From then on, open HandsOff from Launchpad, Spotlight or Applications. To keep it in the Dock: open it, then right-click its Dock icon > Options > Keep in Dock.
- Clicking it opens a Terminal window running the web app and opens the page. Close that window (or Ctrl+C) to stop HandsOff. If it's already running, the icon just opens the page again.
- If macOS says it "can't be opened": right-click `HandsOff.app` > Open > Open, once. Still blocked: System Settings > Privacy & Security > Open Anyway.
- It remembers where this folder is. If you move the folder, run `install_mac_app.command` again. To remove the app, drag it to the Trash.
- Had the old `AutoApply.app`? Running `install_mac_app.command` again removes it and puts `HandsOff.app` in its place. If the old icon was in your Dock, drag it out and keep HandsOff instead.
- Windows users run the source checkout with `start.bat`; there is no native Windows app.

**Cleaning up a tracker.** `python tracker_review.py --profile NAME` lists what it would fix: duplicate rows, rows that match applications you already sent, and (with `require_approval: true`) jobs that were never approved. It changes nothing. Pass `--confirmed applied.csv` (columns: firm, title, date, outcome, optional location/url/req_id) to match against applications you already sent. Add `--apply` to back up `tracker.csv` and apply only the sure changes; the possible ones stay a list in `tracker_review.csv` for you to decide.

| What you want | Command |
|---|---|
| Find new internships (adds rows to the tracker) | `python find_jobs.py` |
| Apply to new rows, no y/n prompt | `python apply.py --yes` |
| Apply to only a few | `python apply.py --yes --limit 3` |
| Apply to one specific link (or several) | `python apply.py "PASTE_LINK_HERE"` |
| Retry ones parked as retry_later (like BDO) | `python apply.py --yes --retry` |
| Open the tracker | `open tracker.csv` |
| Stop a run | Ctrl+C (if stuck, Ctrl+\ or close the window) |

Close the tracker in Excel before running anything, or the script can't save to it.

### Several people (profiles)
Each person has their own folder in `profiles/` (their profile.yaml, secrets.env, tracker, Workday accounts, browser logins, resume, logs). Add `--profile NAME` to any command:

| What you want | Command |
|---|---|
| Add a new person | `python new_profile.py maria` |
| Move the old single-person files into a profile (once) | `python new_profile.py NAME --from-root` |
| Find jobs for one person | `python find_jobs.py --profile maria` |
| Find jobs for everyone (one search, each tracker gets the new rows) | `python find_jobs.py --profile all` |
| Apply for one person | `python apply.py --profile maria --yes` |
| Open their tracker | `open profiles/maria/tracker.csv` |

With only one folder in `profiles/` you can leave `--profile` out. Two different people can run at the same time in two Terminal windows, since each has their own browser. The same person can't run twice at once.

The old single-person layout in the repo root remains supported through January 14, 2027. From January 15, when no profile folder exists, `apply.py` and `find_jobs.py` ask you to migrate first. Run `python migrate.py --name NAME` to copy the root data into `profiles/NAME/`; the root profile and tracker remain in place, and Programs and Scholarships records are copied while the original rows remain. `python new_profile.py NAME --from-root` is also available to move those files.

New person checklist (`new_profile.py` prints it too):
1. Fill in `profiles/NAME/profile.yaml`.
2. Put their Gmail app password and a Workday password in `profiles/NAME/secrets.env`.
3. Put their resume.pdf / transcript.pdf in `profiles/NAME/`.
4. First apply run opens a fresh browser: they sign in to LinkedIn there once.

The root `secrets.env` only holds shared keys (APIFY_TOKEN, FIRECRAWL_API_KEY). Email and Workday passwords are only read from the person's own folder, never from the root file or the shell, so one person's logins never end up in another person's run.

**Privacy:** whoever owns this Mac can read every profile folder, including profile email app passwords and LinkedIn logins. Only keep profiles here for people who are OK with that; otherwise, they should clone the repo on their own computer. An app password can read the whole inbox, so its owner can revoke it any time at myaccount.google.com/apppasswords. `run.log` and `debug_fields.json` hold profile answers (address, GPA, EEO answers): ask before sending them to anyone, Claude included. Each profile can also have its own `firms.yaml` to change its searches.

### While it runs
- It stops at every **review page**. Check the page and decide whether to click Submit yourself, then press **Enter** in Terminal to move on.
- If it says it **couldn't fill something**, fill it in the browser and **don't click Next**. Press Enter and it continues.
- **CAPTCHAs** are always yours to do.
- **If you submit one yourself during any pause**, press Enter (or Continue) as usual: if a confirmation page is open in any tab, the job is marked **submitted** and the run goes on. If it isn't noticed, press **I submitted it** on the web app's pause card instead (in Terminal: type `submitted` and press Enter).
- Email codes are read from Gmail automatically.

---

## 3. Files you fill in

### profile.yaml: applicant details and answers
To start, copy the template, then fill it in:
```
cp profile.example.yaml profile.yaml
open -e profile.yaml
```

| Field | What to put |
|---|---|
| first_name, last_name, email, phone | The applicant's information. The email is used for new accounts |
| address1, city, county, state, postal_code, country | The applicant's home address |
| school, major, degree | e.g. "Hudson New Brunswick", "Finance", "Bachelor". Include the campus: dropdowns list Hudson Camden, Newark and New Brunswick separately, and plain "Hudson" is left for you to pick |
| school_fallback | Optional. Used only in school dropdowns when `school` isn't listed, e.g. "Hudson" takes the first Hudson option |
| grad_year, grad_month | Graduation date, e.g. 2028 and "May" |
| gpa, major_gpa | e.g. "3.6". Leave major_gpa blank to reuse gpa |
| relocate | "Yes" or "No" |
| resume_path | The applicant's resume file name. Put the PDF in this folder |
| transcript_path | The applicant's transcript file name, same folder. Blank if none |
| cover_letter_path | Optional, same folder |
| resume_alt_paths, transcript_alt_paths, cover_letter_alt_paths | Optional lists of other versions, e.g. ["resume.docx", "resume_small.pdf"]. When an upload box says "PDF only" or "1MB max" and the main file doesn't fit, the first one that fits is used. If none fits, the run pauses for a manual upload |
| accept_terms | true = ticks "I agree / I certify" boxes. The applicant is the one certifying |
| linkedin_share_profile | true = shares the applicant's LinkedIn profile when applying, false = doesn't |
| linkedin_url | The applicant's LinkedIn profile link, for "LinkedIn profile" boxes |
| greeting | Optional. An extra Overview headline only this person sees, e.g. `greeting: "You got this."` (one line or a list of up to 5) |
| phone_country | Country for phone code dropdowns. Default "United States" |
| work_history (optional) | For "list your past employers" boxes. Blank = "Please see attached resume." |
| middle_name, pronouns, minor | Optional. Blank = those boxes are left alone |
| class_year | Optional. Year in school for "class standing" dropdowns, e.g. "Junior" |
| honors, coursework, skills | Optional. Typed into boxes with those labels, e.g. "Excel, Python, Bloomberg". A box that takes several values (a multi-select list, or a "type and press Enter" tag box) gets one entry per item; `languages` and `locations_ranked` work the same way |
| sat_score, act_score | Optional. Only fill these if the applicant wants scores shared |
| locations_ranked | Optional list, best first, e.g. ["New York, NY", "Jersey City, NJ"]. Text boxes get all of them, dropdowns the first |
| available_from | Optional. Internship start date for "available start date" boxes, e.g. "06/01/2027" |
| citizenship_status | Optional. For "citizenship status" dropdowns, e.g. "U.S. Citizen". Sponsorship questions still use `answers:` |

**answers:** dropdown, radio and button questions. Each one is a `match` (words to look for in the question) and an `answer` (words in the option to pick). The first match wins, so order matters (keep sponsorship above authorized). The applicant should check:
- Sponsorship: No. Authorized to work: Yes
- Background and conduct questions: No
- Gender, race, Hispanic, veteran: "not wish" (decline to answer). Change these if the applicant wants to answer.

**text_answers:** same idea, but for typed boxes like salary expectations.

**firm_limits (optional):** the most applications to send to one firm, written as `"Firm name": 4`. A tracker firm counts when its name starts with that name, so "Example Bank & Co. LLC" counts for "Example Bank". Sent means submitted, submitted? or check, or flagged interviewing. Once a firm is at its limit, `apply.py` skips its other jobs and writes why in the notes. A link you pass yourself still goes ahead, with a warning.

**essays (optional):** your own pre-written answers for essay boxes ("Why are you interested in...", "Tell us about yourself"). Each one has `keywords` (every word must be in the question) or a `match` regex, an `answer`, and an optional `short` version for tight limits. Answers are cut to the box's word or character limit, ending on a full sentence. They also go into rich-text editor boxes (the ones with a formatting toolbar). Once at least one essay is set, an essay box with no match pauses the run so you can write it yourself. `essays: []` = essay boxes are left for you, as before.

**checkbox_answers (optional):** for "select all that apply" questions. The built-in defaults are:
- Type of employment: Summer / Internship
- Days available: every day

Rules in the YAML file need exact formatting: two spaces before `- match`, four before `answer`, and quotes around the text.

### secrets.env: passwords and keys
Open it with `open -e secrets.env`.

| Key | What it is | Needed? |
|---|---|---|
| EMAIL_APP_PASSWORD | Gmail app password for the profile's email (Google Account > Security > 2-Step Verification > App passwords). 16 letters | Yes, for auto codes |
| WORKDAY_PASSWORD | One password the script uses for every Workday account it creates | Yes, for Workday sites |
| ICIMS_PASSWORD | One password the script uses for iCIMS accounts; a company password in Profile > Accounts overrides it | Yes, for iCIMS sites |
| APIFY_TOKEN | From apify.com > Settings > Integrations. Powers the LinkedIn search | Yes, for find_jobs |
| FIRECRAWL_API_KEY | Only if you add careers_page firms in firms.yaml | Optional |

Never share this file.

### Optional Gmail and Outlook connections

In the web app, open Settings > Email connections to connect an inbox for read-only job email suggestions. Gmail accounts must be added as test users while the shared OAuth app remains in Google's Testing mode. Google Testing refresh tokens expire after seven days. HandsOff warns when about two days remain, then shows **Reconnect** after expiry. If a Gmail connection is older than the age tracking, its expiry can be unknown; reconnect it if a scan cannot refresh access. Outlook connections do not have this seven-day warning.

### firms.yaml: what to search for
- **search_queries:** the LinkedIn searches. Add or remove lines like `"2027 summer analyst restructuring"`.
- **locations:** e.g. `["New York", "NJ"]`. Leave `[]` for anywhere.
- **date_posted:** day, week or month.
- **apify_build (optional):** pin the LinkedIn scraper to an Apify build ID. Omit it to use the actor's default build.
- **apify_max_usd_per_run (optional):** skip LinkedIn searches if their maximum estimated cost would pass this dollar limit.
- **apify_max_usd_per_month (optional):** cap LinkedIn search cost for the current UTC month. HandsOff records estimated reservations and actual result costs in `DATA_ROOT/apify_spend.json`; a failed search keeps its reservation because its cost is unknown. `--estimate` shows searches skipped by either cap.
- **apify_price_per_1000 (optional):** cost per 1,000 results for the estimate and both caps. The default is $0.40. Set it to the price for your Apify plan.
- **LinkedIn result shape check:** if more than half of a search's results are missing a title, company, link or posting date, HandsOff skips that search instead of adding malformed rows.
- **firms (optional):** add a firm's careers link to check it directly every run.
  `firms.watchlist.yaml` has 27 checked boards (Blackstone, KKR, Houlihan Lokey, Apollo...) ready to copy in. `ATS_MAP.md` says which firms can't be read directly and come in through LinkedIn instead.

#### Adding firms from the watchlist (step by step)
`firms.watchlist.yaml` has 27 checked boards (Blackstone, KKR, Houlihan Lokey, Apollo...). Nothing in it runs until you copy it into a person's own file.
1. Give the profile its own search file if needed: `cp firms.yaml profiles/NAME/firms.yaml`. A per-profile file takes precedence. In a source checkout, the shared root `firms.yaml` is used when no profile file exists. In the Mac beta, HandsOff copies the shared `firms.yaml` into its data folder on first use and keeps that copy across app source updates; it does not replace an existing copy.
2. Open `firms.watchlist.yaml` and copy the firms you want (the `- name:` line plus the lines under it) into the `firms:` list of `profiles/NAME/firms.yaml`. Keep the two-space indent.
3. Firms marked `# big` (CIBC, KeyBank, Howden...) list every job they have worldwide. Keep their `queries:` line, or add one like `queries: ["2027 summer", "intern"]`. Without it they hit `workday_max_results` and print a NOTE.
4. Check the plan without spending anything: `python find_jobs.py --profile NAME --estimate`.
5. Run it: `python find_jobs.py --profile NAME`. New jobs land in that person's tracker as `new`.

Example `profiles/NAME/firms.yaml` firms list:
```yaml
firms:
  - name: Blackstone
    workday: https://blackstone.wd1.myworkdayjobs.com/en-US/Blackstone_Campus_Careers
  - name: CIBC                      # big
    workday: https://cibc.wd3.myworkdayjobs.com/search
    queries: ["2027 summer", "intern"]
```
A firm that isn't on the watchlist and isn't Workday, Greenhouse or Lever (see `ATS_MAP.md`) still comes in through the LinkedIn `search_queries`, or add it as `careers_page:` (needs FIRECRAWL_API_KEY). `--profile all` searches once per distinct firms.yaml, so people who share a file don't double the cost.

---

## 4. The tracker (tracker.csv)

Open it with `open tracker.csv`. Every job is one row, and the **status** column says where it stands.

| Status | Meaning |
|---|---|
| new | Not tried yet. `apply.py` picks these up |
| reviewed | Got to the review page. The applicant decides whether to submit |
| submitted? | Workday: the review page was gone after the pause, so the applicant may have clicked Submit. Check the firm's site |
| submitted | Submitted: with --auto-submit, or by you during a pause (the notes column says so) |
| check | Workday: clicked Submit but saw no confirmation (only with --auto-submit). Check the firm's site |
| manual | LinkedIn Easy Apply. Do it by hand |
| retry_later | Site blocked it for now (e.g. too many code attempts). Run with --retry later |
| error: stuck | Ran out of steps before reaching a review page. run.log says where |
| skipped / error | Skipped, or something broke. The notes column says why |

To redo a job, change its status back to `new` and save.

### Job systems (optional)
Label each job with the system its application runs on, so you can pick which to run or test:

    python ats_backfill.py                          # dry run: counts for every person, writes nothing
    python ats_backfill.py --profile NAME --apply   # adds the ats column (keeps a copy of the tracker first)

Then each job in the web app shows its job system and how far that system has been run for real (**Tested to review**, **Partial** or **Untested**), and Applications can filter and sort by it. A LinkedIn job is a guess from the firm's name (ATS_MAP.md), or **Unknown**, until a run reaches the company's site. A tracker without the column works as before.

## Web app extras

These are all in the web app (`python web.py`). Everything here is optional, runs on your own computer and never submits anything.

**Theme.** Settings > Appearance: System (follows your computer, the default), Light or Dark. The whole app changes, sidebar included. The link in the sidebar flips between light and dark in one click.

**This week card.** The sidebar shows how many applications you sent this week against a weekly goal (Settings > Weekly goal, 1 to 50, default 5), your day streak, and what comes next: the next job to apply to, "Running now", or "Needs you". If something closes this week it says so.

**Overview pipeline and charts.** The pipeline shows counts for To apply, At review (or Needs review when approval is on), Submitted, and Interviewing; click a stage to open its Applications filter. The charts can be collapsed to bring the job list higher on screen. Expand them to see 12-week sent/found trends and the status breakdown; click a legend row to open that Applications filter. A "sent" date is the day HandsOff first saw the job as sent. Jobs imported from a sheet, or already sent before this feature existed, use the date they were found instead. Dates are kept in `profiles/NAME/status_history.json` on your computer. Your first real send gets confetti (and a note at 10, 25 and 50 sent). Turn it off in Settings > Celebrations.

**Firm logos.** HandsOff looks for each firm's own site icon by default and shows it when available; otherwise, every job keeps a small tile with the firm's letters (Goldman Sachs is GS). Settings > Firm logos lets you turn icon lookups off. When on, HandsOff contacts only the firm's website for its icon, with no cookies and no profile details; the firm can see your internet address asked for the icon. No logo service is used. Icons are saved in `logo-cache/` (not uploaded to GitHub).

**Bulk actions.** Tick jobs on Applications, then Skip, Mark sent or Retry later. Mark sent asks for a second click. A message offers Undo for 8 seconds. Not available during a run, and jobs already sent can't be skipped or retried this way.

**Saved views.** Above the table, "+ Save this view" keeps the current tab, search and sort under a name (up to 12). The three starter views are "Front office to apply", "Needs a hand" and "Sent". Views live in this browser only, so each computer has its own.

**Export CSV.** Applications > Export CSV saves this view or every job as a spreadsheet file named `handsoff-NAME-DATE.csv`. It opens in Excel or Sheets. Cells that start with `=`, `+`, `-` or `@` get a leading `'` so a posting title can't run as a formula.

**Programs (tracking only).** The Programs tab tracks fellowships, ambassador roles, insight, accelerator, leadership and diversity programs, plus internships you apply to by hand. Nothing on it is ever auto-applied. Each profile keeps two CSVs in `profiles/NAME/programs/` (never uploaded to GitHub), with exactly these 13 columns in this order: `name, organization, type, url, application_platform, deadline, eligibility, paid, hours_per_week, notes, status, source_url, priority`. Load them with `python import_programs.py --profile NAME --kind program FILE.csv` (and `--kind internship` for the internships file; `--dry-run` checks without saving), or with Re-import on the tab. A wrong header rejects the whole file; bad rows are listed with the reason and the rest still import. Running it again updates rows by organization + name and keeps your own My status, notes and submitted date. A row that drops out of the file is kept and marked "Not in latest CSV"; a row moved to the other file keeps your status. Rows show in the file's own order, so pin urgent ones at the top; tick "Sort: priority first" to sort by priority, then the soonest deadline. A link saved in Programs is never auto-applied: `apply.py` refuses it, even with `--yes`. Imported rows are stored in `data/programs.db` (not uploaded). Sample files: `tests/fixtures/programs/`.

**Desktop alerts.** Settings > Desktop alerts: press Turn on, and allow notifications when the browser asks. You get an alert when a run needs you, when a run finishes, and when a job is closing soon, but only while the tab is hidden or the window isn't in front. Pick which kinds you want. If you blocked them, allow notifications for 127.0.0.1 in your browser's site settings (in Chrome or Edge, click the icon left of the address and set Notifications to Allow). On Mac, also check System Settings > Notifications lets your browser show alerts; on Windows, check Focus assist isn't hiding them.

**Retry.** "Retry N" on Overview and Applications (and "Try again" in a job's menu) reruns jobs with status error or retry_later, up to 25 at a time, oldest first. It asks first, opens Chrome and stops at each review page. Needs a hand jobs (manual), "submitted?" and "check" are never included, because they may already be sent or need you.

**Closing dates.** When a posting says "apply by" or "application deadline", HandsOff saves the date when it finds the job. A relative tag such as "Closes in 3 days" shows on the row, amber within 7 days and red within 2. Most postings have no date, and then nothing shows. Set or change one yourself from a job's menu > Set closing date (yours is never overwritten). Overview has a Closing soon card, and you get one reminder a day if something closes within 3 days.

**Application details.** Use the information button at the end of a job row to open its detail drawer. It includes status, posting link, closing date, notes, and a local timeline of status changes made in this browser.

**Command palette and focus mode.** Press `Ctrl/Cmd+K` to jump to a screen, open Settings, change theme, or switch focus mode. Focus mode hides the sidebar while keeping the top controls and an Exit focus button available. `/` still focuses job search.

**Compact rows and Settings.** Choose Compact rows above the Applications list, or in Settings > Workflow, to fit more jobs on screen. Settings categories filter Appearance, Workflow, and Alerts, and the Save/Close buttons stay visible while you scroll.

**Live run progress.** The Live run page shows a four-step progress rail and highlights when the automation is active, finished, or waiting for you. The top bar shows the time of the last tracker or run activity.

**Keyboard shortcuts.** Press `?` anywhere to see them. They do nothing while you type in a box.

| Key | Does |
|---|---|
| `?` | Show the shortcut sheet |
| `/` or Ctrl/Cmd+K | Search jobs |
| `t` | Switch light and dark |
| `g` then `o` / `a` / `d` / `r` / `p` | Go to Overview / Applications / Discover jobs / Live run / Profile |
| `Ctrl/Cmd+K` | Open the command palette |
| `j` / `k` | Next / previous job |
| `x` | Tick the job |
| `o` or Enter | Open the posting |
| `m` | Open the job's menu |
| `n` | Add or edit the note |
| `i` | Mark or unmark interviewing |
| `1` to `7` | Switch tab |
| `c` | Continue a paused run (never submits) |
| Esc | Close menus and dialogs |

---

---

## 5. Setting up another profile (one-time cleanup)
For an existing source checkout, run `python new_profile.py NAME --from-root` to keep the old setup in its own folder, then `python new_profile.py NAME` and follow the checklist in section 2. The new profile starts with no logins, no Workday accounts and an empty tracker, so run `python find_jobs.py --profile NAME` for a fresh list.

## If it stops on something new
Look at `debug_fields.json`. It's a snapshot of the page where it stopped, so send that file along with a screenshot when asking for a fix.

---

## 6. Sharing the code with other people (GitHub)

The code lives in a private GitHub repo. Each person's info, passwords, resume, logins and tracker stay on their own laptop.
`.gitignore` keeps these off GitHub: the whole profiles/ folder, secrets.env, profile.yaml, accounts.json, browser-profile/, every PDF/Word file, tracker files, run.log, debug_fields.json, venv/.

### Owner: first-time upload (once)
1. On github.com: **New repository** → name `autoapply` → **Private** → don't add a README → Create.
2. In Terminal:
```
cd ~/Desktop/autoapply
git init
git add .
git status
```
3. Check the `git status` list. It must NOT show profiles/, secrets.env, profile.yaml, any .pdf, tracker.csv or browser-profile. If it does, stop and ask.
4. Then (replace YOUR-USERNAME):
```
git commit -m "First upload"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/autoapply.git
git push -u origin main
```
If it asks for a password, GitHub needs a **personal access token**, not your password: github.com → Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate, tick **repo**. Paste it as the password. (Or run `brew install gh`, then `gh auth login`, which handles this for you.)
5. Add people: repo → **Settings → Collaborators → Add people** → their GitHub username.

### New person: set up (once)
```
cd ~/Desktop
git clone https://github.com/OWNER-USERNAME/autoapply.git
cd autoapply
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
python new_profile.py THEIR_NAME
```
Then follow the checklist it prints (profile.yaml, secrets.env, resume and transcript in `profiles/THEIR_NAME/`). Put the shared APIFY_TOKEN in the root `secrets.env`.

### Everyday
| What | Command |
|---|---|
| Get everyone's latest fixes | Nothing to do: HandsOff updates itself each time it opens (see below) |
| Share a fix you made | `git add .` → `git commit -m "what you fixed"` → `git push` |
| See what you changed | `git status` |

**Automatic updates.** Each time HandsOff opens (HandsOff.app, start.command, start.bat or `python web.py`), it gets the newest version from GitHub first, installs any new packages it needs, then starts. While it's open it checks every 30 minutes and shows "A new version of HandsOff is ready" with an **Update and restart** button (not during a run). Your profiles, trackers, passwords and resumes are never part of an update and are never touched.
If this copy was left on a test branch, it switches back to main by itself (the test branch stays on the computer). It skips the update, says why, and starts the version you have when: there's no internet; you changed one of HandsOff's own files (it names them); this copy has its own saved commits; or the test branch has commits main doesn't have yet. Working on a branch on purpose: create an empty file named `.stay-on-branch` in the folder (`touch .stay-on-branch`; it's never uploaded) and HandsOff stays on your branch, or turn updates off completely with `HANDSOFF_NO_UPDATE=1 python web.py`. To update by hand: `python updater.py` (`--check` only looks). Copies from before auto-update: see "Had HandsOff before it updated itself?" in README.md.

If `git pull` says there's a conflict, don't guess: send a screenshot.
Before every `git push`, glance at `git status` to make sure no personal file slipped in.

## LinkedIn pacing (R6)
To keep your LinkedIn account safe, HandsOff opens LinkedIn job pages slowly: a random 20 to 60 second wait before each one (not before the first of a run), at most 40 per day, and none between 23:00 and 07:00 in batch and retry runs. A job that is held back keeps its status and gets a short note, and the next run picks it up. Company-site jobs are not affected. Links you pass yourself are never refused, they only get the wait and a warning.

Keys in profile.yaml (all optional):
- `linkedin_pacing: true` (`false` turns it all off)
- `linkedin_daily_cap: 40` (`0` = no cap; counted per local day in `profiles/<name>/pacing.json`)
- `linkedin_gap_seconds: [20, 60]` (min, max, max 600)
- `linkedin_night: "23:00-07:00"` (`""` = no night window)

To turn it off, set `linkedin_pacing: false`.

## Questions HandsOff always leaves to you (R1)
HandsOff never makes up an answer to these: criminal history, disability, salary or pay expectations, and relatives or family who work at the firm.
It fills the rest of the page, then pauses once and lists them with the reason. Answer them in the browser, don't click Next or Submit, and press Continue.
If you write a rule about the subject in `answers:` (for example `match: "salary"`), HandsOff uses it. A broad rule like "have you ever" does not count.
To add your own never-answer questions, put regexes under `never_answer:` in profile.yaml. These always pause, even if a rule matches.
To let a subject be answered by rules again, list it under `allow_auto:` (criminal, disability, salary, relatives).
A wrong pattern or name is refused with a clear message before the run starts. This works with `profile_answers_first` on or off.

## Live picture of the browser (R24)

In Live run, a small card shows a recent picture of the browser page, for when Chrome is behind other windows. The run takes the picture right before every pause, so while it waits for you the card shows the page that needs you. Click it to see it larger. While a password box is on the page, the card says so and shows no picture.

- The picture is a file in your own folder (`live.jpg`, `live.json`), removed when the run ends. It is never in a problem report and never uploaded.
- Settings > "Show a live picture of the browser" hides the card in this browser.
- `live_thumbnail: false` in profile.yaml stops the run from taking pictures at all.
- Workday applications don't take pictures yet.

## Pause timer, quiet hours and a daily cap (R7)

- The Live run screen shows how long the run has been waiting for you at a pause ("Waiting 12 min"). It updates every 30 seconds and survives a page reload.
- `quiet_hours: "23:00-07:00"` in profile.yaml: batch and retry runs start no new application in that window. The one in progress finishes.
- `daily_application_cap: 20`: batch and retry runs stop after that many applications started in a local day (`0` = no cap).
- When either one applies, the run ends with a line like `Stopped: Daily application cap reached (20) 2026-11-29`. Jobs not reached keep their status.
- Links you pass by hand only get a warning. These keys are separate from `linkedin_pacing`: turning that off does not turn them off.

## Placeholders in saved answers (R10)
In `essays:` and `text_answers:` you can write `{firm}`, `{desk}`, `{location}` and `{title}`. Each application fills them from that job, for example `I want to join {firm}'s {desk} team in {location}.`
The text is filled first and cut to the box's length afterwards, so a long firm name can make HandsOff use the `short` version.
To type a real brace, write `{{` or `}}`. This only applies to an answer that has a placeholder; any other answer is typed exactly as written.
If the job has no value (say no desk) or the name is unknown (like `{salary}`), the box stays empty and the run pauses once and lists it. Dropdown and radio `answers:` never use placeholders. Workday applications do not fill them yet.

## A resume per desk (R16)
If you keep one resume per kind of job, list them in profile.yaml:
```yaml
resumes_by_desk:
  "IB|investment banking": resume-ib.pdf
  "S&T|sales|trading": resume-st.pdf
```
Each pattern is a regex, any case. For each application the first pattern that matches the job's desk wins, else the first that matches its title; no match uses `resume_path`. Put the files in your profile folder (or give a full path). If the site's box doesn't take that file (PDF only, size limit), the next file in `resume_path` and `resume_alt_paths` is tried. A missing file is noted in the log and `resume_path` is used. The Health check lists each file. Workday applications do not use this yet.

## Fill first, review after (R20)
`python apply.py --yes --queue 5` fills up to 5 applications to their review page first, each in its own browser tab, without stopping between them. Then it brings each tab to the front, one by one, for you to check. HandsOff never clicks Submit.

- N is 1 to 10. Only for batch and `--retry` runs, and not with `--auto-submit`.
- Pauses that need you right away (CAPTCHA, emailed code, fields it can't answer) still happen at once.
- Workday and LinkedIn Easy Apply rows run the normal way, in place.
- A review page that expired while waiting is reloaded once; if the form is gone the row becomes `retry_later`.
- If HandsOff closes mid-queue, rows not yet reviewed keep their status and get a note.
- In the web app, Applications has a switch, "Fill first, review after" (off by default, remembered per browser). When it is on, the apply buttons start the run with `--queue 5`. The Live run strip reads "Filling 2 of 5", then "Review 1 of 4", and a "Queued" list at each pause shows which applications wait. Runs for links you pick by hand ignore the switch.

## Confidence colors on the review page (R15)
Off by default. Put `confidence_outlines: true` in profile.yaml and, at a review page, each field HandsOff filled gets a colored outline: green = sure (your own answer), amber = check (a built-in rule), red = guess. A small legend sits in the bottom right corner. The same levels as the "What I filled" sheet. The outlines are removed before anything is clicked and when you press Enter. Only review pages are painted; Workday is not wired yet.

## Disk use (R13)
Settings > Disk use shows how much space HandsOff uses: your data folder and, in the Mac app, its app versions, Python environments, browsers and logs. It only shows sizes; nothing is deleted from the page. The Mac app removes old browser builds on its own once no kept version needs them. If an update needs a big download, the launcher window offers "Start the current version now, update next time".

## What's new card (R18)
After HandsOff updates, the Overview shows "What's new since you last opened HandsOff": up to 10 titles of the changes merged since the version this browser last saw, and "and N more" when there are more. Click Dismiss to hide it. The first time you open HandsOff nothing is shown. The list holds titles only, no descriptions or names. Which version you last saw is kept in this browser.

## Passwords in the keychain (R12)
On a Mac, the Gmail app password, Workday password and iCIMS passwords (shared and per company) you save in HandsOff go into the macOS keychain instead of `profiles/NAME/secrets.env`. If a profile still has them in plain text, Settings > Passwords lists which ones (never the values) and "Move my passwords to the keychain" moves them: each is copied, read back, and only then removed from the file. The Doctor screen warns while any are left in the file. Without a keychain (some Linux setups) nothing changes: passwords stay in secrets.env. Shared keys (APIFY_TOKEN, FIRECRAWL_API_KEY) always stay in the root secrets.env. The keychain doesn't move with your files to a new Mac; set the passwords again there.

## Editing question rules and essays (R2)
Profile & answers > Question rules lets you add, change, delete and reorder your answers without editing the file: dropdown and Yes/No rules, text box answers, and a "Never answer" list of patterns that always pause for you. The first pattern that matches a question wins, so order matters; use the arrow buttons to move a rule. At the top, "Common questions" shows how many everyday questions get an answer and lists the rest, each with an "Add a rule" button that fills in a pattern for you. The Essays tab does the same for saved essay answers (keywords or a pattern, the answer, and an optional short version). Saving keeps the comments in profile.yaml and a backup copy, refuses a broken pattern (it tells you which row), and waits while a run is going. Edit file still shows the whole file.

## Blank fields before a batch (R8)
On Applications, next to the Apply buttons, HandsOff may say "3 fields the next jobs usually ask for are blank: phone, gpa, available from". It looks at the forms it has filled before for the same job systems as your next 10 jobs and names the profile fields those forms asked for that your profile leaves blank. It shows names only, never values, and never stops a run. "Fix in Profile" opens your details. Nothing shows until HandsOff has seen at least one form.

## Firms (R21)
The Firms screen lists every firm in your tracker and Programs. Pick one to see its jobs and their status, its programs, and your own notes: contacts (name, role, how you met), interview dates and free notes. Notes are saved in `profiles/NAME/firm_notes.json` on this computer only. They are never in a problem report, and you can save them while a run is going.
## Move to a new Mac (R19)
Settings > Move to a new Mac saves this profile (profile.yaml, tracker, resume and other files, notes) in one encrypted file, up to 85 MB, using a passphrase you choose (8 characters or more). Chrome sign-ins stay behind. Passwords kept in the keychain are only included if you tick "Include passwords from the keychain"; passwords still in the profile's `secrets.env` are part of the encrypted profile copy. On the new Mac, open HandsOff, go to the same place, choose the file and type the passphrase. It never overwrites a profile that already exists; give it a new name instead. A wrong passphrase changes nothing. From Terminal: `python move_mac.py export NAME OUT.handsoff [--include-passwords]` and `python move_mac.py import FILE.handsoff [--as NEW_NAME]`.

## Calendar (R22)
The Calendar screen shows a month of dates in one place: closing dates of jobs you haven't sent yet, Programs deadlines, and the interview dates you saved on the Firms screen. Use the arrow buttons or PageUp / PageDown to change the month, and Today to come back. Export .ics downloads the same dates for Apple Calendar, Google Calendar or Outlook; importing it again updates the events instead of adding copies.

# HandsOff Master Guide

HandsOff searches for Summer 2027 finance internships, keeps your application and program tracking on this computer, and helps fill supported application forms in a visible browser. This guide covers both the source checkout and the separate Mac beta app.

## Start here

### Mac beta app

Download **HandsOff-macos-universal.dmg** from [GitHub Releases](https://github.com/knietoagomez-blip/handsoff-releases/releases/tag/beta), open it, drag HandsOff to Applications, then launch it. The first launch prepares Python, packages, and Chromium; it needs an internet connection and can take several minutes.

The beta is unsigned. If macOS blocks it, use **System Settings > Privacy & Security > Open Anyway**, or Control-click the app in Applications and choose **Open**. The app stores its data in `~/Library/Application Support/HandsOff/data`. It is separate from a source checkout. See [Mac beta distribution details](docs/mac-beta-distribution.md).

### Source checkout on Mac or Windows

On Mac, install dependencies once:

```sh
cd ~/Desktop/autoapply
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

On Windows, open Command Prompt in the checkout and run:

```bat
py -3 -m venv venv
venv\Scripts\activate
python -m pip install -r requirements.txt
playwright install chromium
```

There is no native Windows app. On Mac, double-click `start.command`; on Windows, double-click `start.bat`. Both start the local web app. You can also run `python web.py` from the activated environment. The dashboard is at `http://127.0.0.1:8765`.

### Create a profile

Create one profile for each person. Replace `NAME` with a short lowercase folder name:

```sh
python new_profile.py NAME
```

Fill in `profiles/NAME/profile.yaml`, add that person's resume and transcript PDFs to `profiles/NAME/`, and put personal passwords in `profiles/NAME/secrets.env`. The script prints a checklist. The first application run opens a fresh browser profile for that person to sign in to any sites they use.

Different profiles keep separate trackers, browser sign-ins, passwords, and notes. Add `--profile NAME` to commands that accept a profile. `find_jobs.py --profile all` searches once per distinct search configuration and adds results to each profile's tracker.

## Profiles, answers, and privacy

[`profile.example.yaml`](profile.example.yaml) is the complete reference for supported profile fields and their meanings. Common entries include name and contact details, school, major, degree, GPA, graduation date, resume and transcript file names, work history, and optional answers. Put the files named in the profile in that profile's folder. Only provide information the applicant wants to share. `accept_terms: true` lets the automation check certification boxes, so use it only when the applicant agrees to those terms.

In `profile.yaml`:

- `answers` holds dropdown, radio, and button rules; the first matching rule wins, so order matters.
- `text_answers` holds answers for text boxes.
- `essays` holds saved answers for longer prompts, optionally with keywords or a pattern and a shorter version. An essay prompt without a matching saved answer pauses for you.
- `never_answer` lists questions that should always pause. Some sensitive question types are left for you unless the profile has a specific rule for them.
- `firm_limits` can cap how many submitted or interview-tracked jobs count for a firm.

On supported non-Workday forms, saved text can use `{firm}`, `{desk}`, `{location}`, and `{title}` placeholders, and `resumes_by_desk` can choose among resume files. Workday does not currently use those two options.

Use **Profile** in the web app to edit rules and essays, reorder them, and test rules against common questions. The source file remains available for editing. Keep GPA and other answers current and check them on each review page.

Personal keys such as `WORKDAY_PASSWORD`, `ICIMS_PASSWORD`, and `EMAIL_*` belong in the person's `secrets.env`, not the shared root file. The root `secrets.env` is for shared service keys such as `APIFY_TOKEN` and optional `FIRECRAWL_API_KEY`. On a Mac with keychain support, passwords saved in Settings can be stored in the macOS keychain; shared search keys remain in the root file. Never commit secrets or profile files.

Profiles and application files are local to the computer. The Mac beta and source checkout have separate data. Whoever can access the computer account can access its local profiles. Check logs and debug snapshots for personal details before sharing them.

## Search for jobs

Run a cost preview before a LinkedIn search:

```sh
python find_jobs.py --estimate
python find_jobs.py --profile NAME
```

`firms.yaml` controls LinkedIn search phrases, locations, and optional direct company career pages. Add a per-profile `profiles/NAME/firms.yaml` to customize searches for that person. `firms.watchlist.yaml` contains example career pages to copy. `ATS_MAP.md` describes known employer application systems. A direct `careers_page` source needs `FIRECRAWL_API_KEY`. LinkedIn searches use Apify and may incur charges; the estimate calls no search service. Optional per-run and monthly search spending caps are available in `firms.yaml`.

Search results are filtered for the configured season and role types before they are added to `profiles/NAME/tracker.csv`. Check the company and posting before applying; listings can be stale or misclassified. `python tracker_review.py --profile NAME` reports likely duplicates and previously sent applications without changing anything. Add `--apply` only after reviewing its proposed changes; it makes a backup first.

## Applications and review safeguards

The web app provides Overview, Applications, Discover jobs, and Live run screens. The command-line equivalents are:

| Task | Command |
|---|---|
| Find postings | `python find_jobs.py --profile NAME` |
| Apply to new tracker rows, at most 25 | `python apply.py --profile NAME --yes` |
| Limit a run | `python apply.py --profile NAME --yes --limit 3` |
| Retry `retry_later` rows | `python apply.py --profile NAME --yes --retry` |
| Open a specific posting | `python apply.py --profile NAME "JOB_URL"` |
| Open the tracker | `open profiles/NAME/tracker.csv` on Mac |

`--yes` skips the terminal confirmation prompt; it does not mean submit the application. By default, the run pauses at the site's review page. Check the answers and decide whether to submit on the site yourself, then continue the run. CAPTCHA, verification-code, and unanswered-field steps also need you. Easy Apply postings are marked for manual handling. The web app does not submit applications. The CLI has an explicit `--auto-submit` option that can submit applications on supported flows; do not use it unless you intend that.

The tracker status describes what happened:

| Status | Meaning |
|---|---|
| `new` | Not tried yet |
| `reviewed` | Reached a review page; you decide whether to submit |
| `submitted` | Submission was confirmed after you submitted during a pause or used CLI `--auto-submit` |
| `submitted?` | A Workday review page disappeared after a pause; submission may have occurred, so check the employer's site |
| `check` | CLI `--auto-submit` clicked Submit but could not confirm the result |
| `manual` | Complete this application by hand |
| `skipped` | The job was skipped; check the notes column for why |
| `error` | The run stopped with an error; check the notes column |
| `retry_later` | The site blocked or deferred the attempt; use `--retry` to try these rows again |
| `review` | Waiting for your approval before applying; only used when `require_approval` is on |
| `ineligible` | Marked ineligible during approval review; only used when `require_approval` is on |

Applications opens on Active (everything but Ineligible and Skipped); All shows every row. On Applications, the star in front of a job keeps it at the top of every list. Each job also gets a role label (IB, S&T, PE, AM, Research, Credit, Risk, Quant, Corp Dev, Consulting, SWE or Other), guessed from its title; use the **Role** filter or sort, or pick the right role from the row's ⋯ menu. The same menu records an outcome (Assessment, First round, Superday, Offer, Rejected) and has **Remove from tracker**; Undo puts the row back, and a later job search won't add a removed job again. Ticking rows gives **Remove N** for several at once. A small person badge shows how many contacts you saved for that firm on the Firms screen; click it to open the firm. Overview's **A few good fits** shows the roles you pick there (asked once) or in Profile first.

Close the tracker in Excel or Numbers before a run so the app can save it. Change a row back to `new` if you want to retry it.

Optional safeguards include:

- `require_approval` to hold discovered jobs for review before they can run.
- LinkedIn pacing settings such as `linkedin_gap_seconds`, `linkedin_daily_cap`, and `linkedin_night`; batch and retry runs observe them.
- `quiet_hours` and `daily_application_cap` for batch and retry runs.
- `--queue N` or the web app's **Fill first, review after** switch to fill several applications to their review pages, then inspect them one at a time. Urgent pauses still stop immediately; queue size is 1 to 10, and Workday and Easy Apply use their normal flow.
- `confidence_outlines: true` to show confidence colors for filled fields at a review pause.

These settings do not replace checking the site, answers, eligibility, or certification language yourself.

For Workday applications, Live run also shows sign-in and form-step progress. When `live_thumbnail` is enabled, it can show a recent page picture; the picture stays hidden while a password field is visible. Clear GPA cutoff questions use `gpa` or `major_gpa` from the profile, with strict comparisons for “above” and inclusive comparisons for “at least”; `never_answer` still takes priority, and unclear questions fall back to your existing answer rules. The **What's empty?** required-fields list is available for generic form snapshots; Workday's separate debug dump does not currently populate that list.

## Programs, scholarships, firms, and calendar

These screens are for tracking. Their records are separate from the job tracker, and they are never auto-applied to.

### Programs

Programs tracks fellowships, insight and leadership programs, and internships you apply to by hand. Import CSV files with the exact 13-column header:

`name, organization, type, url, application_platform, deadline, eligibility, paid, hours_per_week, notes, status, source_url, priority`

```sh
python import_programs.py profiles/NAME/programs/programs.csv --profile NAME --kind program --dry-run
python import_programs.py profiles/NAME/programs/programs.csv --profile NAME --kind program
```

Use `--kind internship` for the internship file. Re-import updates the imported fields while keeping your own status and notes. Imports are stored in the local `data/programs.db`, not `tracker.csv`. A URL in Programs is not an application command; apply on the sponsor's site and update your tracking status.

### Scholarships

Scholarships can be imported from a CSV or discovered from Scholarship America. A scholarship is added to your list only after you accept it from the review queue. Discovery runs only when you ask; it is not scheduled. It normally checks open and opening-soon pages, with a daily request cap. A dry run reports the crawl plan and request use without fetching scholarship pages.

```sh
python discover_scholarships.py --profile NAME run --dry-run
python discover_scholarships.py --profile NAME run
python discover_scholarships.py --profile NAME queue
python discover_scholarships.py --profile NAME show ID
python discover_scholarships.py --profile NAME accept ID
python discover_scholarships.py --profile NAME reject ID
python discover_scholarships.py --profile NAME ignore ID
```

Use `--include-closed` to put closed pages in the queue, and `--only N` to limit pages fetched in one run. `reject` can be shown again if the page reopens; `ignore` suppresses it. You can inspect saved HTML offline with `discover_scholarships.py parse FILE.html`.

For manual scholarship lists, `import_scholarships.py FILE.csv --profile NAME --dry-run` checks a CSV before import. The header is exactly:

`organization, name, cycle_year, url, source_url, award_min, award_max, award_type, renewable, need_based, recommendations, eligibility, notes, deadline, status, priority, last_verified`

Export with `python import_scholarships.py --profile NAME --export OUT.csv`; add `--with-mine` to include your status, notes, submitted dates, and flagged rows. Scholarship records are kept in their own tables in `data/programs.db`, not in the job tracker. Apply on the scholarship provider's site yourself.

### Firms and Calendar

The Firms screen groups firms found in your tracker and Programs, each with its logo. With no firm picked it shows a summary: totals, the firms with the most jobs, your next interviews, and contacts to follow up with this week. For each firm you can keep local contacts (with an optional follow-up date), notes, and interview dates. A short description of the firm and its website come from Wikipedia (only the firm's name is sent; answers are cached on this computer); **Edit** replaces it with your own text, or **Add a description** when Wikipedia has no company page. The same description appears in the job details (ⓘ) panel. Set `HANDSOFF_NO_WIKIPEDIA=1` to turn these lookups off.

The Calendar screen shows deadlines (unsent job closing dates and Programs deadlines), interview dates and contact follow-ups recorded on Firms. Use its month controls or export an `.ics` file for a calendar app.

## Settings and optional tools

- **Email connections:** Optional Gmail or Outlook access can suggest likely interview, deadline, follow-up, or materials-request messages. It is read-only: HandsOff does not send, delete, or mark messages as read. Suggestions stay local until you accept them. In Settings > Email connections, choose **Connect** for Gmail. For Outlook, choose **Setup**, enter a public OAuth client ID from a desktop/public-client app registration, add the redirect URI `http://127.0.0.1:8765/oauth/email/callback`, and grant delegated [`Mail.Read`](https://learn.microsoft.com/en-us/graph/api/user-list-messages?view=graph-rest-1.0). Replace `8765` if the app uses another port. On a source checkout, Gmail also needs the shared OAuth client's `HANDSOFF_GOOGLE_CLIENT_SECRET` supplied by the project maintainer; the Mac beta includes its configured credential. Each person authorizes their own inbox. If the shared Google OAuth consent screen is in Testing mode, only accounts listed as test users can connect and refresh tokens expire after seven days; Settings shows an expiry and offers Reconnect after expiration. See [Google's OAuth token guidance](https://developers.google.com/identity/protocols/oauth2) and check with the project maintainer for the current consent-screen setup.
- **Email verification codes:** To read a verification code from an inbox during an application, configure the profile's email address and IMAP settings in `secrets.env`. Gmail commonly uses an App Password. If not configured or the code is not found, HandsOff pauses for you to enter it.
- **Settings:** Open Settings at the bottom of the sidebar. Pick a section on the left or search for a setting; every change saves right away.
- **Keys:** Settings > Keys shows whether your Apify token (and Firecrawl key, when your firms list uses careers pages) is set. **Check keys online** tests them; nothing is sent until you press it.
- **Keychain:** On supported Macs, use Settings > Passwords to move personal plain-text passwords into the macOS keychain. The move copies and verifies each secret before removing it from the file. Keychain entries do not move with the profile to a new Mac.
- **New season:** `python new_season.py --profile NAME --year YEAR` previews a season rollover. Add `--apply` to archive the old tracker and update season settings. If `firms.yaml` is shared, HandsOff asks before changing it for every profile.
- **Move a profile to another Mac:** Settings > Move to a new Mac creates an encrypted `.handsoff` file using a passphrase you choose. Browser sign-ins stay behind. Keychain passwords are included only if you choose to include them; passwords still in `secrets.env` are part of the encrypted profile. Import does not overwrite an existing profile. See [move commands](#move-a-profile-with-the-cli).
- **Appearance and workflow:** Dropdown lists open in the HandsOff style and work with the mouse or keyboard (Space or Enter opens, arrows and typing move, Enter picks, Escape closes). Theme, compact rows, saved views, keyboard shortcuts, alerts, focus mode, and local export options are optional. Settings and the `?` shortcut sheet describe the available controls.

## Move a profile with the CLI

```sh
python move_mac.py export NAME NAME.handsoff
python move_mac.py export NAME NAME.handsoff --include-passwords
python move_mac.py import NAME.handsoff --as NEW_NAME
```

The passphrase is requested interactively and is not put on the command line. Choose at least eight characters. An encrypted profile file can be up to 85 MB. Browser sign-ins are not included. `--include-passwords` includes keychain passwords; plain-text secrets in the profile are already part of the encrypted file. Import under a new profile name if that profile already exists.

The move file contains the selected profile folder. It does not include the shared Programs and Scholarships database or Scholarship America discovery queue, so those records are not transferred by this feature.

## Move from the old root layout

The legacy single-person layout is supported through **January 14, 2027**. From January 15, 2027, if there is no profile folder, create one before running job commands.

For a copy that preserves the old root files, run:

```sh
python migrate.py --name NAME
```

This copies the old profile into `profiles/NAME/`, including Programs and Scholarships records. It leaves the old root profile and tracker in place.

Migration carries accepted Programs and Scholarships list records, but not the Scholarship America discovery queue or its crawl history.

To move the old root files into a new profile instead, use this before the cutoff:

```sh
python new_profile.py NAME --from-root
```

That moves the root profile files, tracker, account/browser files, documents, and personal keys from root `secrets.env` into the new profile. Shared keys remain in root `secrets.env`. Use one migration path, not both on the same data.

## Troubleshooting

- If the tracker will not save, close it in Excel or Numbers and try again.
- If an application pauses, follow the message in Live run or the terminal. Fill any missing field yourself, then continue without clicking Next or Submit unless you intend to proceed on the employer's site.
- If a form keeps stopping on a question, review the question rules in Profile. Do not add a rule unless the applicant's answer is certain.
- If a run fails, inspect the notes column and, when needed, `profiles/NAME/run.log` and `profiles/NAME/debug_fields.json`. These can contain personal answers; review them before sharing.
- If the browser is already open for a profile, wait for that person's run to finish before starting another. Different profiles can run separately.

For project context and implementation details, see [CLAUDE.md](CLAUDE.md). For Mac release details, see [docs/mac-beta-distribution.md](docs/mac-beta-distribution.md).


## New in December 2026
Short notes on each new feature.

### Behind the scenes
HandsOff can now use your own Anthropic key (Settings > Keys > AI drafts) for drafts you read and edit yourself. Nothing is sent or filled by itself. Firm headlines come from Google News and only the firm's name is sent.

### M1 Job tags
**Class year and visa filters.** After a job search, Applications shows small badges such as Sophomores, No sponsorship and US work auth, taken from the posting text. Set your class year and whether you need visa sponsorship in Settings > Job filters. Applications then starts on your class year, and a box lets you hide jobs that say they won't sponsor. Jobs that say nothing are never hidden. These are hints from the words in the posting, so read the posting before you rely on them. Older jobs found before this update have no badges until a search sees them again.

### M2 Inbox reader
**Inbox reader.** Connect Gmail or Outlook in Settings > Email (or give an email app password), then Settings > Inbox reader > Scan now. HandsOff only reads mail; it never sends, deletes or marks anything. For each job you have sent it looks for assessments, interview invitations, offers and rejections. Sure matches are set on the job for you and listed under "From your inbox" on Overview with an Undo. Anything unsure, every offer, and "we received your application" emails are suggestions: Apply or Dismiss. Outcomes you set yourself are never overwritten. Assessment due dates appear on the Calendar. Turn off the automatic part in Settings > Inbox reader.


### M3 Calendar additions
- **Opens (est.)** on the Calendar: when a program usually opens, guessed from last year or taken from the firm's page when it states a date. It always says so, so check the firm's site. It shows firms you already track (turn on `opens_all` in prefs to see all) and follows your class year. Hide it with "Show estimated openings".
- **Suggested early programs** on Programs: insight, diversity and early-ID programs. "Add to Programs" tracks one. HandsOff never applies to Programs for you.
- **Assessment due dates**: in an application's menu choose "Add assessment due date". It appears on the Calendar with a link to practice.

### M4 Interview prep and drafts
**Interview prep.** On Firms, pick a firm and press Interview prep. You get a short about, recent headlines, the jobs you have there, technical topics for each desk (tick them off as you study), behavioral questions, your notes and any assessment dates. Print it if you like.

**"Why this firm" draft.** Pick a desk and press Draft. HandsOff sends Claude only the firm's description and headlines, the desk, and your school, major and class year. The text appears in a box you can edit. Words marked [check] are guesses: verify or delete them. Save as essay adds it to your Profile essays, only when you press it. It needs your Anthropic key in Settings > Keys.

**Thank-you notes.** For 14 days after an interview date you saved on Firms, the Overview shows a Thank-you notes card. Draft makes a plain template, with no key needed. Draft with AI uses your key. Copy it and send it yourself. HandsOff never sends it.

### M5 Essay warnings, fill counts, essays export
**Same essay warning.** If you use the same essay answer for one firm's different desks, the pause screen says so and the job gets a "Same essay" badge. Check that it still fits.

**Resume per desk.** In Profile, "Resume per desk" lets you pick a resume file for IB, S&T and other kinds of job. Put the files in your HandsOff folder first.

**Essays in Chrome.** In Profile, "Use your essays in Chrome" downloads your saved essays as a file. Import it in the HandsOff Chrome extension. It stays on your computer.

**Share fill counts.** Settings > Privacy. Off unless you turn it on. It sends counts only: job system, step reached, how many fields were filled or left blank. Never what you typed, never which jobs.

### M6 Guided setup
**Guided setup.** The Get started card on the Overview has a "Start guided setup" button until you accept the terms. It walks through eight short steps: read the terms, import details from your resume, check your details, pick roles, class year and sponsorship, choose firms to watch, add your Apify key, connect your inbox (optional) and run a first search. Every step except the first can be skipped.

**Import from your resume.** Choose a PDF (or use the resume saved in your profile). HandsOff reads it on your Mac; the file is not uploaded and not kept. You see a table of what it found, tick what to save and fix any value. Details already in your profile are never replaced, and work history is only added when your profile has none. Scanned resumes with no text can't be read.

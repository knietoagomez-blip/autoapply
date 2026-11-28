# HandsOff: Summer 2027 finance internships

<img src="mac/icon.png" alt="HandsOff icon" width="96">

Finds Summer 2027 paid front-office and middle-office finance internships (IB, S&T, PE, corp dev, AM, credit, risk...) and fills out the applications in a visible browser. It makes or signs into accounts, uploads the resume and transcript, answers the standard questions from your profile, and pauses for CAPTCHAs, email codes, review pages and anything it can't answer. It never submits unless you pass `--auto-submit`.

Full user guide: [START_HERE.md](START_HERE.md). Notes for Claude Code: [CLAUDE.md](CLAUDE.md).

**Mac only for now.** `apply.py` checks for keypresses with `select.select` on stdin, which crashes on Windows. On Windows, use WSL or a Mac until that is fixed.

## Mac beta app (no Terminal setup)

Download **HandsOff-macos-universal.dmg** for Apple silicon or Intel Macs from [GitHub Releases](https://github.com/knietoagomez-blip/handsoff-releases/releases/tag/beta). Open the disk image, drag HandsOff to Applications, then open it. The app window prepares Python, the required packages and Chromium on first launch, then opens the local dashboard. That first setup needs an internet connection and can take several minutes. The public release repository is separate from the private development repository. The current beta checks for updated app source each time it opens.

This is an unsigned beta. macOS may block its first launch. If it does, open **System Settings → Privacy & Security**, scroll to **Security**, click **Open Anyway** next to HandsOff, then confirm. If that button is not shown, open Applications, Control-click HandsOff, choose **Open**, then confirm. If you later replace the app with a newer download, macOS may ask again. Source-code updates install on launch without replacing the app. No Developer ID account is needed for this beta.

HandsOff stores profiles, resumes, trackers, credentials and browser sign-ins in `~/Library/Application Support/HandsOff/data`, outside the replaceable app code. The native launcher and beta release process are described in [docs/mac-beta-distribution.md](docs/mac-beta-distribution.md).

## Used HandsOff before from Terminal? Move your old data into the app

If you used to start HandsOff from a folder (for example `~/Desktop/autoapply` with `start.command`), the new app won't see that data at first. The app keeps its data in `~/Library/Application Support/HandsOff/data`; the old version kept it in the folder itself. Nothing is lost. These steps copy it over. It takes about five minutes.

**Open Terminal** (Cmd + Space, type `Terminal`, press Enter) and do every step in that **same window**. Paste each block, press Enter, and wait for it to finish.

1. **Quit HandsOff** (HandsOff menu > Quit, or Cmd + Q). Then stop the old version if it's still running:
   ```
   lsof -nP -iTCP:8765 -iTCP:8766 -sTCP:LISTEN
   ```
   If that prints anything, note each number under `PID` and run `kill 12345` (your number instead of 12345). If it prints nothing, you're fine. You can also just close the old Terminal window that runs `start.command`. This matters: an old copy that's still running keeps saving to the old folder.

2. **Tell Terminal where both folders are.** If your old folder isn't on the Desktop, change the first line (or type `OLD=`, drag the folder into the window, and press Enter).
   ```
   OLD=~/Desktop/autoapply
   NEW="$HOME/Library/Application Support/HandsOff/data"
   mkdir -p "$NEW"
   ```

3. **Back up both folders** to your Desktop first, just in case:
   ```
   tar -czf ~/Desktop/handsoff-old-backup.tgz --exclude venv -C "$(dirname "$OLD")" "$(basename "$OLD")"
   tar -czf ~/Desktop/handsoff-app-backup.tgz -C "$NEW/.." data
   ```

4. **Find the profile the app made.** When you open the new app it usually makes its own blank profile and reads that one first, so your old files go inside it:
   ```
   ls "$NEW/profiles"
   ls "$OLD/profiles"
   ```
   - **Most people:** the first line shows a name (for example `kenny`) and the second says `No such file`. Put that name in place of `NAME` and run:
     ```
     DEST="$NEW/profiles/NAME"
     ```
   - **Both say `No such file`:** run
     ```
     DEST="$NEW"
     ```
   - **The second line shows names** (you had several profiles in the old folder): run the line below, then skip to step 5.
     ```
     cp -Rp "$OLD/profiles" "$NEW/"
     ```

   Unless you skipped ahead, copy your files into that profile:
   ```
   cd "$OLD"
   for f in profile.yaml secrets.env tracker.csv accounts.json status_history.json firms.yaml email_oauth.json email_suggestions.json email_events.json learn_pending.json browser-profile; do
     [ -e "$f" ] && cp -Rp "$f" "$DEST/" && echo "copied $f"
   done
   find . -maxdepth 1 \( -name '*.pdf' -o -name '*.docx' \) -exec cp -p {} "$DEST/" \; -print
   ```

5. **For everyone**, copy the shared keys, search settings and Programs list:
   ```
   for f in secrets.env firms.yaml data; do [ -e "$OLD/$f" ] && cp -Rp "$OLD/$f" "$NEW/" && echo "copied $f"; done
   ```

6. **Open HandsOff** again (if it was open, quit it with Cmd + Q first). Your profile, tracker, answers and sign-ins should be back.

Nothing is deleted. Your old folder stays exactly as it was, as a backup. From now on, open only the **HandsOff app** and not `start.command`, so you don't end up with two copies that drift apart.

**If something looks wrong** (still empty, an error, the wrong profile), don't try to fix it by hand. Quit HandsOff and send a screenshot of the Terminal window to whoever set up HandsOff for you. Both backups are on your Desktop.

## Had HandsOff before it updated itself? Update once by hand
HandsOff now gets the newest version by itself every time it opens. Copies set up before that (before November 27, 2026) don't have this yet, so they need one last update by hand. It takes about two minutes and doesn't touch your profile, tracker, passwords or resume.

1. Close HandsOff if it's open (close its Terminal window).
2. Open **Terminal**: press Cmd + Space, type `Terminal`, press Enter.
3. Copy each line below into Terminal and press Enter after each one. Wait for each to finish before the next.
   ```
   cd ~/Desktop/autoapply
   git checkout main
   git pull
   venv/bin/python -m pip install -r requirements.txt
   bash install_mac_app.command
   ```
   - The first line goes to the HandsOff folder. If yours isn't on the Desktop, type `cd ` (with a space), drag the `autoapply` folder into the Terminal window, and press Enter.
   - `git checkout main` and `git pull` get the newest main version. The `pip` line adds anything new HandsOff needs (it can take a minute).
   - The last line makes (or refreshes) the HandsOff icon in your Applications folder, so you can open it from Launchpad, Spotlight or the Dock.
4. Open HandsOff from its icon.

If any line shows an error (for example "Your local changes would be overwritten"), stop there and send a screenshot to whoever set up HandsOff for you. Don't try to force it.

**After this, there's nothing to do.** Each time HandsOff opens, it checks GitHub, moves to the newest version and starts. If the copy was left on a test version, it goes back to the main one by itself, as long as nothing on your computer would be lost; if something would be, it starts the version you have and tells you why. While it's open, it also checks every 30 minutes and shows an **Update and restart** button.

On Windows, do the same in Command Prompt: `cd` to the autoapply folder, then `git checkout main`, `git pull` and `venv\Scripts\python -m pip install -r requirements.txt`, and open HandsOff with `start.bat`.

## Setup (once)
```
cd ~/Desktop/autoapply
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
python new_profile.py NAME      # makes profiles/NAME/ and prints a checklist
```
Then, following the checklist:
1. Fill in `profiles/NAME/profile.yaml` (start from the copy of `profile.example.yaml` it made).
2. Put the resume and transcript PDFs in `profiles/NAME/`.
3. Put that person's passwords in `profiles/NAME/secrets.env`: `WORKDAY_PASSWORD` (one strong password for all their Workday accounts) and, optionally, `EMAIL_APP_PASSWORD` for reading verification codes.
4. Put the shared keys in the root `secrets.env`:
   - `APIFY_TOKEN` (apify.com > Settings > API & Integrations). Searches LinkedIn logged out, so nobody's account is touched. About $0.40 per 1,000 jobs.
   - `FIRECRAWL_API_KEY` (optional, firecrawl.dev). Only needed for `careers_page` firms in firms.yaml.

### Optional email connections
In Settings, connect Gmail or Microsoft Outlook to find likely interview, deadline, follow-up, and materials-request emails. Email access is read-only; HandsOff never sends, deletes, or marks messages as read. Scans are limited to the last 90 days and at most 100 messages per connected inbox. Suggestions remain local until you accept them. OAuth tokens are stored in the operating system credential store; extracted excerpts and suggestions are profile-local.

Gmail uses the shared HandsOff Desktop OAuth client with PKCE, so you only need to click **Connect** and approve read-only access to your own account. No per-person OAuth setup is needed; the Mac beta includes the shared Desktop client credential, which cannot access an inbox by itself. Each person still approves read-only access to their own account. The app is currently in Google's Testing mode and only accounts added as test users can connect; refresh tokens in Testing expire after seven days. Production use requires Google's OAuth verification for the restricted Gmail scope. For Outlook, create a Microsoft public app registration with delegated `Mail.Read`, set the localhost callback `http://127.0.0.1:8765/oauth/email/callback`, then enter its public client ID under Settings > Email connections > Setup. Replace `8765` if HandsOff runs on another port.

Already had the old single-person layout (profile.yaml, tracker.csv etc. in the root)? Run `python new_profile.py kenny --from-root` once to move them into `profiles/kenny/`.

## Several people
Each applicant has their own folder in `profiles/` with their profile, secrets, tracker, Workday accounts, browser logins, resume and logs. Add `--profile NAME` to any command. With only one folder you can leave it out.

Personal keys (`EMAIL_*`, `WORKDAY_PASSWORD`) are only read from the person's own `secrets.env`, never from the root file or the shell, so they can't leak between people. Two different people can run at the same time; the same person can't run twice at once (their browser profile would be in use).

## Use
**Easiest: the web app.**
```
python web.py                   # opens http://127.0.0.1:8765
```
It has an overview dashboard, the full applications table, a Discover jobs page, a live view of each run, the profile editor with a rule tester, and a person switcher at the bottom of the sidebar. When a run needs you (CAPTCHA, code, review page) it shows a "Needs you" card: do the step in the browser, then press its button. It only listens on your own computer and never auto-submits.

**From Terminal:**
```
python find_jobs.py [--profile NAME|all]   # new postings -> tracker.csv (all = one search, every tracker)
python apply.py --yes                      # works through every "new" row (--limit N)
python apply.py --yes --retry              # retries rows marked retry_later
python apply.py --yes "JOB_URL"            # one posting (LinkedIn or company link); several URLs ok
```
LinkedIn postings: `apply.py` clicks Apply and follows it to the firm's own site. Workday sites go through the Workday flow; Phenom, Oracle, iCIMS and other sites go through the generic form filler. Easy Apply jobs are marked `manual` for doing by hand.

Optional: list specific firms in `firms.yaml` to check their career sites directly each run (Workday, Greenhouse, Lever, or any careers page via Firecrawl). A person's folder can have its own `firms.yaml`.

Role filter lives in `classify.py`: front office (IB, S&T, research, PE, VC, HF, credit, AM, corp dev, corporate banking) and middle office (risk, treasury, product control, valuation, FP&A, compliance, strategy). Ops, tech, audit, accounting, Associate/MBA, full-time and unpaid postings get dropped.

## Web app extras
Settings and tools in the web app, all optional: a light, dark or system theme, a "This week" goal card, Overview pipeline and collapsible charts, firm logos (real site icons when available, with letter tiles as a fallback), compact rows, focus mode, an application detail drawer and status timeline, live run progress, closing-date tags and reminders, bulk actions with Undo, saved views, CSV export, desktop alerts, one-click Retry, and keyboard shortcuts. Details are in [START_HERE.md](START_HERE.md#web-app-extras).

Shortcuts (press `?` in the app for the full list): `Ctrl/Cmd+K` opens the command palette, `/` searches jobs, `g` then `o` / `a` / `d` / `r` / `p` go to a screen, `j` / `k` move through jobs, `x` ticks, `o` opens the posting, `n` note, `i` interviewing, `t` theme, `c` continues a paused run.

## The tracker
`profiles/NAME/tracker.csv` opens in Excel or Numbers. Columns: firm, desk (front/middle), title, location, posted, url, status, notes, found (plus optional interviewing, my_notes and closes). Close it before a run, or the script can't save it.

| Status | Meaning |
|---|---|
| new | Not tried yet. `apply.py` picks these up |
| reviewed | Got to the review page. You decide whether to submit |
| submitted? | Workday: the review page was gone after the pause, so you probably clicked Submit. Check the firm's site |
| submitted | The script clicked Submit (only with `--auto-submit`). Workday also waits for a "thank you" page |
| check | Workday: clicked Submit but saw no confirmation (only with `--auto-submit`). Check the firm's site |
| manual | LinkedIn Easy Apply. Do it by hand |
| retry_later | Site blocked it for now (e.g. too many code attempts). Run `--retry` later |
| review | Held back for a person to approve first (only with `require_approval` on) |
| ineligible | Doesn't fit her eligibility settings (only with those on) |
| skipped / error | Skipped, or something broke. The notes column says why ("stuck after 15 steps" is an error) |

Set a row back to `new` to retry it. The web app's status menu offers new, reviewed, submitted, submitted?, check, manual, skipped, error and retry_later.

## Optional extras (all off until you turn them on)
- **Cost preview:** `python find_jobs.py --estimate` shows the searches and the most they can cost, and calls nothing. After a search, a summary shows what each query found.
- **Import your own sheet:** Applications > Import my sheet (or `python import_tracker.py SHEET.csv --profile NAME`, add `--apply` to save) adds jobs you already applied to from a .csv or .xlsx. Rejected and ghosted rows are left out, Interviewing rows get the flag, and jobs already in the tracker are updated instead of added twice.
- **Tracker cleanup:** `python tracker_review.py [--profile NAME] [--confirmed applied.csv]` lists applications already sent, duplicates and never-approved jobs. It's a dry run; `--apply` backs up the tracker and makes the sure changes only.
- **Checked job boards:** `firms.watchlist.yaml` has 27 employer boards to copy into a person's `firms.yaml`. `ATS_MAP.md` says which job system every other employer uses.
- **Approval and her own answers first:** `require_approval` and `profile_answers_first` in `profile.yaml` (commented in `profile.example.yaml`). Eligibility, duplicate checks and the broader role filter are also settings; they're documented in the handoff notes, not yet in this guide. Full-time jobs always stay manual.

## Auto verification codes (optional)
When a site emails a code, the script can read it from the inbox and type it in. Read-only: it never sends, deletes or marks mail as read, and only looks at emails from the last few minutes.

Gmail: turn on 2-Step Verification, create an App Password at myaccount.google.com/apppasswords, and put it in `profiles/NAME/secrets.env` as `EMAIL_APP_PASSWORD`. Other providers: also set `EMAIL_IMAP_HOST` (Outlook/Hotmail: outlook.office365.com, Yahoo: imap.mail.yahoo.com). If the inbox differs from profile.yaml's email, set `EMAIL_ADDRESS`. Without these, it pauses and asks you to type the code.

## Notes
- The first run at each firm is the slowest. If it keeps stopping on the same question, add a rule to `answers` in profile.yaml (first match wins, so order matters).
- The browser keeps its logins in `profiles/NAME/browser-profile/`, and `accounts.json` tracks which Workday sites already have an account.
- Never commit personal files. profiles/, secrets.env, profile.yaml, PDFs, trackers and browser-profile/ are in .gitignore; check `git status` before every commit.

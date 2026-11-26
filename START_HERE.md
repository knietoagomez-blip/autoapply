# AutoApply: Master Guide

Everything lives in this folder: `Desktop/autoapply`.

---

## 1. Open Terminal in the right place (every time)

```
cd ~/Desktop/autoapply
source venv/bin/activate
```

You know it worked when the prompt starts with `(venv)`.

---

## 2. The commands

| What you want | Command |
|---|---|
| Find new internships (adds rows to the tracker) | `python find_jobs.py` |
| Apply to new rows, no y/n prompt | `python apply.py --yes` |
| Apply to only a few | `python apply.py --yes --limit 3` |
| Apply to one specific link | `python apply.py "PASTE_LINK_HERE"` |
| Retry ones parked as retry_later (like BDO) | `python apply.py --yes --retry` |
| Open the tracker | `open tracker.csv` |
| Stop a run | Ctrl+C (if stuck, Ctrl+\ or close the window) |

Close the tracker in Excel before running anything, or the script can't save to it.

### While it runs
- It stops at every **review page**. Check the page and decide whether to click Submit yourself, then press **Enter** in Terminal to move on.
- If it says it **couldn't fill something**, fill it in the browser and **don't click Next**. Press Enter and it continues.
- **CAPTCHAs** are always yours to do.
- Email codes are read from Gmail automatically.

---

## 3. Files you fill in

### profile.yaml: who she is and how to answer
To start, copy the template, then fill it in:
```
cp profile.example.yaml profile.yaml
open -e profile.yaml
```

| Field | What to put |
|---|---|
| first_name, last_name, email, phone | Her info. The email is the one every new account gets made with |
| address1, city, county, state, postal_code, country | Her home address |
| school, major, degree | e.g. "Rutgers", "Finance", "Bachelor" |
| grad_year, grad_month | When she graduates, e.g. 2028 and "May" |
| gpa, major_gpa | e.g. "3.6". Leave major_gpa blank to reuse gpa |
| relocate | "Yes" or "No" |
| resume_path | Her resume's file name. Put the PDF in this folder |
| transcript_path | Her transcript's file name, same folder. Blank if none |
| cover_letter_path | Optional, same folder |
| accept_terms | true = ticks "I agree / I certify" boxes. She's the one certifying |
| linkedin_share_profile | true = shares her LinkedIn profile when applying, false = doesn't |
| linkedin_url | Her LinkedIn profile link, for "LinkedIn profile" boxes |
| phone_country | Country for phone code dropdowns. Default "United States" |
| work_history (optional) | For "list your past employers" boxes. Blank = "Please see attached resume." |

**answers:** dropdown, radio and button questions. Each one is a `match` (words to look for in the question) and an `answer` (words in the option to pick). The first match wins, so order matters (keep sponsorship above authorized). She should check:
- Sponsorship: No. Authorized to work: Yes
- Background and conduct questions: No
- Gender, race, Hispanic, veteran: "not wish" (decline to answer). Change these if she wants to answer.

**text_answers:** same idea, but for typed boxes like salary expectations.

**checkbox_answers (optional):** for "select all that apply" questions. The built-in defaults are:
- Type of employment: Summer / Internship
- Days available: every day

Rules in the YAML file need exact formatting: two spaces before `- match`, four before `answer`, and quotes around the text.

### secrets.env: passwords and keys
Open it with `open -e secrets.env`.

| Key | What it is | Needed? |
|---|---|---|
| EMAIL_APP_PASSWORD | Gmail app password for her email (Google Account > Security > 2-Step Verification > App passwords). 16 letters | Yes, for auto codes |
| WORKDAY_PASSWORD | One password the script uses for every Workday account it creates | Yes, for Workday sites |
| APIFY_TOKEN | From apify.com > Settings > Integrations. Powers the LinkedIn search | Yes, for find_jobs |
| FIRECRAWL_API_KEY | Only if you add careers_page firms in firms.yaml | Optional |

Never share this file.

### firms.yaml: what to search for
- **search_queries:** the LinkedIn searches. Add or remove lines like `"2027 summer analyst restructuring"`.
- **locations:** e.g. `["New York", "NJ"]`. Leave `[]` for anywhere.
- **date_posted:** day, week or month.
- **firms (optional):** add a firm's careers link to check it directly every run.

---

## 4. The tracker (tracker.csv)

Open it with `open tracker.csv`. Every job is one row, and the **status** column says where it stands.

| Status | Meaning |
|---|---|
| new | Not tried yet. `apply.py` picks these up |
| reviewed | Got to the review page. She decides whether to submit |
| submitted | Submitted (only with --auto-submit) |
| manual | LinkedIn Easy Apply. Do it by hand |
| retry_later | Site blocked it for now (e.g. too many code attempts). Run with --retry later |
| skipped / error | Skipped, or something broke. The notes column says why |

To redo a job, change its status back to `new` and save.

---

## 5. Handing it to her (one-time cleanup)
1. Make her `profile.yaml` from `profile.example.yaml`. Put her resume and transcript in the folder.
2. Put her keys in `secrets.env`.
3. Delete the `browser-profile` folder and `accounts.json` (they hold Kenny's test logins).
4. Delete `tracker.csv`, then run `python find_jobs.py` for a fresh list.

## If it stops on something new
Look at `debug_fields.json`. It's a snapshot of the page where it stopped, so send that file along with a screenshot when asking for a fix.

---

## 6. Sharing the code with other people (GitHub)

The code lives in a private GitHub repo. Each person's info, passwords, resume, logins and tracker stay on their own laptop.
`.gitignore` keeps these off GitHub: secrets.env, profile.yaml, accounts.json, browser-profile/, every PDF/Word file, tracker files, run.log, debug_fields.json, venv/.

### Owner: first-time upload (once)
1. On github.com: **New repository** → name `autoapply` → **Private** → don't add a README → Create.
2. In Terminal:
```
cd ~/Desktop/autoapply
git init
git add .
git status
```
3. Check the `git status` list. It must NOT show secrets.env, profile.yaml, any .pdf, tracker.csv or browser-profile. If it does, stop and ask.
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
cp profile.example.yaml profile.yaml
```
Then fill in `profile.yaml`, make `secrets.env` (section 3), and drop their resume and transcript PDFs in the folder.

### Everyday
| What | Command |
|---|---|
| Get everyone's latest fixes (do this before each run) | `git pull` |
| Share a fix you made | `git add .` → `git commit -m "what you fixed"` → `git push` |
| See what you changed | `git status` |

If `git pull` says there's a conflict, don't guess: send a screenshot.
Before every `git push`, glance at `git status` to make sure no personal file slipped in.

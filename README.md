# Summer '27 auto-apply

Finds Summer 2027 postings on firm career sites, then runs Workday applications in a visible browser:
makes or signs into the account, uploads the resume, fills contact info and the standard yes/no questions,
and pauses for CAPTCHAs, email codes, and anything it can't answer.

## Several people
Each applicant gets a folder in `profiles/` (`python new_profile.py NAME`), and every command takes `--profile NAME`.
Personal passwords (EMAIL_APP_PASSWORD, WORKDAY_PASSWORD) then go in `profiles/NAME/secrets.env`; exported ones are ignored
so they can't leak between people. See START_HERE.md section 2.

## Setup (once)
```
pip install -r requirements.txt
playwright install chromium
cp profile.example.yaml profile.yaml     # fill it in
```
Put her resume in this folder as `resume.pdf`.

Set one strong password for all her Workday accounts (8+ chars, upper, lower, number, symbol):
- Mac: `export WORKDAY_PASSWORD='...'`
- Windows: `setx WORKDAY_PASSWORD "..."` then reopen the terminal

Keys (set them the same way as the password):
- `APIFY_TOKEN` (apify.com > Settings > API & Integrations). Searches LinkedIn logged out, so her account is never touched.
  Costs about $0.40 per 1,000 jobs, so the free monthly credit covers daily runs.
- `FIRECRAWL_API_KEY` (optional, firecrawl.dev). Only needed for `careers_page` firms in firms.yaml.

LinkedIn postings: `apply.py` opens the posting, clicks Apply, and follows it to the firm's own site.
Workday sites get auto-filled. Easy Apply and other sites open for her to do by hand.

Optional: add specific firms to `firms.yaml` to check their career sites directly every run (Workday, Greenhouse, Lever, or any careers page via Firecrawl).

Role filter lives in `classify.py`: front office (IB, S&T, research, PE, VC, HF, credit, AM, corp dev, corporate banking)
and middle office (risk, treasury, product control, valuation, FP&A, compliance, strategy). Ops, tech, audit,
accounting etc. and anything marked unpaid get dropped.

## Use
```
python find_jobs.py            # adds new postings to tracker.csv
python apply.py                # works through every "new" row
python apply.py --yes --auto-submit   # fully hands-off except CAPTCHAs
python apply.py <job url>      # one posting
```
`tracker.csv` opens in Excel/Sheets and has a `desk` column (front/middle). Status: new, skipped, reviewed, submitted, check, stuck, error, manual.
Set a row back to `new` to retry it.

## Notes
- The first run at each bank is the slowest. Workday forms vary by bank, so if it keeps stopping on the same question,
  add a rule to `answers` in profile.yaml.
- Banks not on Workday (GS, JPM, etc. use other systems) open in the browser for her to do by hand.
- The browser keeps its logins in `browser-profile/`, and `accounts.json` tracks which banks already have an account.

## Auto verification codes (optional)
When a site emails a code ("Confirm your identity"), the script can read it from the inbox and type it in.
Read-only: it never sends, deletes, or marks mail as read, and only looks at emails from the last few minutes.

Gmail: turn on 2-Step Verification, then create an App Password at myaccount.google.com/apppasswords.
```
export EMAIL_APP_PASSWORD='abcd efgh ijkl mnop'
```
Other providers: also set `EMAIL_IMAP_HOST` (Outlook/Hotmail: outlook.office365.com, Yahoo: imap.mail.yahoo.com).
If the inbox email differs from profile.yaml's email, set `EMAIL_ADDRESS` too.
Without these set, it just pauses and asks you to type the code.

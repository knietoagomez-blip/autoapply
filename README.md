# HandsOff

HandsOff finds Summer 2027 finance internships and helps you track and fill applications in a visible browser. It searches configured job sources, keeps results in a local tracker, fills supported application forms from a profile, and pauses for you when it reaches a review page or needs an answer.

The [Master Guide](START_HERE.md) covers setup, profiles, applications, tracking, and troubleshooting.

## Mac beta app

Download **HandsOff-macos-universal.dmg** for Apple silicon or Intel Macs from [GitHub Releases](https://github.com/knietoagomez-blip/handsoff-releases/releases/tag/beta). Open the disk image, drag HandsOff to Applications, and launch it. The first launch prepares Python, packages, and Chromium; it needs internet access and can take several minutes.

The beta is unsigned, so macOS may ask you to allow its first launch in **System Settings > Privacy & Security**. The app keeps profiles, trackers, resumes, credentials, and browser sign-ins in `~/Library/Application Support/HandsOff/data`. This data is separate from any source checkout. See [Mac beta details](docs/mac-beta-distribution.md).

## Run from a source checkout

Source checkouts run on macOS and Windows. On macOS, install the dependencies once:

```sh
cd ~/Desktop/autoapply
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
python new_profile.py NAME
```

On Windows, create and activate a virtual environment with Python, install `requirements.txt`, run `playwright install chromium`, then use `start.bat`. There is no native Windows app. On macOS, `start.command` launches the web app; `python web.py` also works from an activated environment.

For a short path from installation to first run, see [the setup steps](START_HERE.md#start-here).

## What it does

- Searches LinkedIn and configured company career pages for matching roles. `--estimate` previews LinkedIn search cost without searching.
- Tracks applications, programs, scholarships, firms, and dates locally. Programs and scholarships are tracking tools; HandsOff does not apply to them.
- Fills supported application forms in a visible browser using your profile, then stops at review pages and other questions that need you.
- Offers optional review safeguards such as approval mode, per-firm and daily caps, LinkedIn pacing, a fill-first review queue, and confidence outlines.
- Provides a local web dashboard for managing profiles, trackers, and review steps, with favorites, role labels (IB, S&T, PE...), outcomes, quick remove with Undo, and a count of your saved contacts at each firm.

Search and form support varies by employer and application system. Some pages still need you to complete a step manually. HandsOff is not a guarantee that a posting is current or that an application is complete.

Tracker status names are `new`, `reviewed`, `submitted`, `submitted?`, `check`, `manual`, `skipped`, `error`, and `retry_later`. When `require_approval` is on, `review` and `ineligible` are also used. See [Applications and review safeguards](START_HERE.md#applications-and-review-safeguards) for what each means.

## Review and privacy

Normal runs pause before the final application submission so you can review the site and decide. The web app does not submit applications. The command-line tool has an explicit `--auto-submit` option; it can submit where supported, so do not use that option unless you intend it.

Profiles, resumes, trackers, notes, and browser sign-ins stay on your computer and are excluded from Git. The app can optionally read connected mail for suggestions or verification codes; those mail features do not send, delete, or mark messages as read. Share logs or problem reports only after checking them for personal information.

See the [Master Guide](START_HERE.md) for setup, safety controls, privacy details, migrations, and feature instructions.


## New in December 2026
This update adds job tags, an inbox reader, early-program openings, interview prep with optional AI drafts (your own Anthropic key), same-essay warnings, opt-in fill counts and guided setup. See START_HERE.md for each feature.

### M1 Job tags
HandsOff reads the posting text it sees during a job search and tags jobs that name a class year (freshman to senior) or say they won't sponsor a visa or need US work authorization. Tags show as small badges and as filters on Applications; they never hide a job that says nothing. They are hints from the words, so check the posting. Tags stay on your computer in your profile folder.

### M2 Inbox reader
HandsOff can read your recruiting email (read-only) and set outcomes like assessment, first round, superday or rejected on the matching job. Sure matches are set for you with an Undo; offers and "we received your application" are only suggested. An outcome you set yourself is never changed. Settings > Inbox reader turns it off.


### M3 Calendar additions
The Calendar can show estimated opening dates for early programs (guessed from last year, or stated by the firm), a "Suggested early programs" card on Programs with Add to Programs, and assessment due dates added from an application's menu. Programs stay tracking only.

### M4 Interview prep and drafts
Firms > a firm > Interview prep opens a printable page: about, recent headlines, your jobs there, technical topics by desk to tick off, behavioral questions, your contacts and notes, and assessments. It can also draft a "Why this firm" answer. After an interview, the Overview offers a thank-you note you can edit and copy. Drafts need your own Anthropic key (Settings > Keys). They are only shown to you: HandsOff never sends, fills or saves them by itself.

### M5 Essay warnings, fill counts, essays export
- **Same essay warning.** If you send the same essay answer to one firm for two different desks, HandsOff tells you at the pause ("This essay also went to ... at ... Check it fits.") and marks the jobs "Same essay". It keeps only a fingerprint of each essay, not the text.
- **Resume per desk.** Profile > "Resume per desk" picks a different resume for each kind of job. If the desk and title don't decide it, the words of the posting do.
- **Essays in Chrome.** Profile > "Use your essays in Chrome" downloads your saved essays as a file for the HandsOff Chrome extension. The file stays on your computer.
- **Share fill counts** (Settings > Privacy, off by default). Counts only: job system, step reached, how many fields were filled or left blank. Never what you typed, never which jobs.

### M6 Guided setup
Guided setup and resume import: the Get started card offers a short walkthrough. Importing from a resume PDF happens on your Mac (nothing uploaded, nothing kept), and only the details you tick are saved into blank fields.

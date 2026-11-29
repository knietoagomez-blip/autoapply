# HandsOff: visual upgrades and quality-of-life plan

Written Nov 27, 2026 against main at `dd110bb` (after PR 53). Plan only: no feature code is in this PR.
Each chunk below is meant to be built by its own Sonnet thread, from the prompt at the end of its section.

Approved scope (The owner, Nov 27):

- **Visual:** full-app dark/light toggle; fill the sidebar's empty space (next-run / streak card); firm logos in job rows; charts (applications over time, status breakdown); a celebration the first time an application is sent.
- **QOL:** bulk actions in the tracker (skip, mark sent, retry); saved filters; desktop notifications when a run finishes or needs a hand; one-click retry of "needs a hand" items; CSV export; reminders for postings that are closing; keyboard shortcuts.

---

## 1. What the code looks like today (the facts the plan depends on)

- **The whole page is one file**, `webapp/index.html` (1,040 lines: CSS, HTML shell, one inline `<script>`). Every screen is a string built by `vOverview()`, `vApps()`, `vDiscover()`, `vRun()`, `vProfile()` and written with `innerHTML` in `render()`. Handlers are bound after each render (`bindTable()`, `bindActions()`). Twelve features written straight into this file by parallel threads would conflict on nearly every merge. That is the main problem this plan solves (chunk F0).
- **web.py** is a stdlib HTTP server. GET routes: `/`, favicon, a fixed `STATIC` dict (only the wordmark font), then token-checked `/api/*`. POST routes are an `if u.path == ...` chain in `do_POST`. Token is the `X-Token` header or `?token=` query. web.py must not import `paths.py` / `tracker.py`.
- **Theme:** a light/dark toggle already exists, but only for the main area (`:root[data-theme="light"]`, sidelink "Light main area", `localStorage aa_theme`). The sidebar is always cream (`--side:#efebe3`) and has hard-coded colors (`.cheer` `#e6e5d8`, `.who .menu` `#fbf9f5`, hovers `rgba(0,0,0,.04)`).
- **Sidebar:** brand, nav, then a big empty gap, then the `.cheer` card pinned with `margin-top:auto`, theme + help links, person switcher. `.cheer` is hidden under 900px.
- **Notifications:** already partly there. `notify(title, body)` fires a desktop `Notification` only when the tab is hidden and permission is granted; `alertUser()` on a pause; one on run end. The bell (`#notify`) asks permission. No preferences, no "needs a hand" summary.
- **Bulk select:** checkboxes exist on Applications (`S.selected`, `#all`), but outside approval mode the only bulk action is "Apply to N selected". Approval mode adds Approve / Mark ineligible / Mark skipped / Move to review via `/api/approve` and `/api/mark` (`approval.MARKS`). Rows in `SENT` (`submitted`, `submitted?`, `check`) can't be ticked.
- **Retry:** "Retry N later" button runs `apply.py --retry` (rows in `retry_later` only). `apply.py` URL mode applies to any URL it's given, whatever its status; approval mode re-checks with `approval.select`.
- **Dates:** rows have `posted` and `found` (YYYY-MM-DD). There is **no record of when a status changed**, so "applications over time" has nothing to plot yet. The importer sets `found` to the applied date for imported rows.
- **Deadlines:** nothing stores a closing date. Descriptions (`desc`) are available inside `find_jobs.py` for LinkedIn, Greenhouse, Lever and (fetched) Workday, then dropped before saving.
- **Person-owned columns:** `csvstore.USER_COLS = ["interviewing", "my_notes"]`, written only by `/api/annotate` (`save_rows(..., user_cols=True)`); every other save copies them from disk. A column is only added to an old tracker when a row first has it.
- **Tests that pin behavior byte for byte:** `test_approval.UnchangedWhenOffTests` runs old code (BASE commit) and new code on the same tracker and compares `apply.py` output, the tracker file bytes, and the web app's `/api/tracker` and `/api/status` replies. `test_discovery` does the same for `find_jobs.py`. **Anything that adds a column or a key to every row, or changes the `/api/tracker` reply, breaks these.** This shapes the data design below.
- **Page tests:** `test_web_ui.py`, `test_web_speed.py`, `test_my_notes.py`, `test_import.py` drive the real server over a sandbox (`test_approval.Sandbox`, `Web`, `Base`, `row()`) with headless Chromium. CI (`.github/workflows/tests.yml`) runs every `test_*.py`, about 20 minutes.
- **Offline:** the page must work with no network (font bundled, everything inline). Google Fonts is the only external load and it degrades fine.
- **Off limits:** `workday.py` (Jeremy). None of these chunks needs it.

---

## 2. Shape of the solution

1. **F0 Foundation** goes first, alone. It splits nothing that already works; it adds extension points so every later chunk lives in its **own files**:
   - `webapp/app/<feature>.js` and `webapp/app/<feature>.css`, one pair per chunk, all pre-created as empty stubs and already linked from `index.html`.
   - A small hook object `HO` in `index.html`: named **slots** (places in the page a chunk can add HTML to), **events**, a **keyboard registry**, a **settings dialog**, and `HO.notify`.
   - A backend route table (`webext.py`) with stub modules, so backend chunks never edit `do_GET` / `do_POST`.
   - The data the visual chunks need: a per-person **status history** file (when each job was first seen sent), and a person-owned **`closes`** column.
2. **Wave 1**: seven chunks in parallel, each touching only its own files (plus a short, named exception list).
3. **H Docs** last: README, START_HERE, CLAUDE.md, roadmap issue #3, screenshots.

```
F0 Foundation ──► A Theme + sidebar card ─┐
                  B Charts + celebration  │
                  C Firm logos            │
                  D Tracker tools         ├──► H Docs + roadmap
                  E Alerts + retry        │
                  F Closing dates         │
                  G Keyboard shortcuts  ──┘
```

Wave 1 chunks have **soft** links only, through `HO` (for example the sidebar card shows "2 closing this week" only if chunk F has published `HO.data.closingSoon`). Any chunk can merge in any order and the app works after each merge.

Suggested roadmap IDs for issue #3: F0 = T35, A = T36, B = T37, C = T38, D = T39, E = T40, F = T41, G = T42, H = T43.

### File ownership (who may edit what)

| Chunk | Owns (creates or edits freely) | May also edit (only these spots) |
|---|---|---|
| F0 | `webapp/app/*` stubs, `webext.py`, `history.py`, `bulk.py` + `logos.py` stubs, `test_web_foundation.py`, `test_history.py` | `index.html`, `web.py`, `csvstore.py` (USER_COLS), `.gitignore` |
| A | `app/theme.js/.css`, `app/sidebar.js/.css`, `test_web_theme.py` | `index.html`: the `/* sidebar */` CSS block and the `#theme` sidelink markup only |
| B | `app/charts.js/.css`, `app/celebrate.js/.css`, `test_web_charts.py` | `index.html`: delete `appliedCard()` + its CSS + its call in `vOverview` |
| C | `logos.py`, `firm_domains.yaml`, `app/logos.js/.css`, `test_logos.py` | `.gitignore` (one line) |
| D | `bulk.py`, `app/bulk.js/.css`, `app/views.js/.css`, `app/export.js`, `test_web_bulk.py` | none |
| E | `app/notify.js/.css`, `app/retry.js/.css`, `test_web_alerts.py` | `index.html`: remove the `#retry` button in `vApps()` and its line in `bindActions()` |
| F | `deadlines.py`, `app/deadlines.js/.css`, `test_deadlines.py` | `find_jobs.py`: one call where new rows are built |
| G | `app/keys.js/.css`, `test_web_keys.py` | none |
| H | `README.md`, `START_HERE.md`, `CLAUDE.md`, issue #3 | none |

Rule for everyone: if a chunk needs a hook F0 didn't provide, it does **not** edit `index.html` around it. It says so in its PR and the hook is added in a tiny follow-up PR (or by whoever merges second). This is the one rule that keeps parallel merges clean.

---

## 3. Shared rules for every chunk (paste-in context for each Sonnet thread)

- App name is **HandsOff** in every user-facing string. Keep `autoapply`, module names, `AUTOAPPLY_*` env vars and `aa_` localStorage keys as they are.
- Say "the user" or "each profile" in docs, never "her". The owner's style: short, direct, no filler, **no em dashes** in UI text, docs or PR text.
- Never submit applications, never use `--auto-submit`, never touch `workday.py`.
- Never commit secrets or personal files; run `git status` before each commit. New per-person files go in `profiles/<name>/` (already ignored); anything at the repo root that holds personal data goes in `.gitignore`.
- **Offline first:** no CDN scripts, no chart libraries, no external images in the page. Icons go in the existing `P` icon map pattern (inline SVG). Anything that reaches the network is opt-in and done by `web.py`, never by the page.
- **Don't change what existing tests pin:** no new keys on every tracker row, no new fields in the `/api/tracker` reply, no change to `apply.py` / `find_jobs.py` output when the feature has nothing to do. Run `test_approval.py`, `test_discovery.py`, `test_web_ui.py`, `test_status_list.py` before opening the PR.
- **Code style of the page:** same as `index.html`: plain ES2020, template strings, `esc()` every value that came from the tracker or profile, `ic()` for icons, colors only from CSS variables (both themes), `prefers-reduced-motion` turns animation off. Chunk files must not run DOM code at load time except registering with `HO` (they load before the core script).
- **Tests:** one new `test_*.py` per chunk, built on `test_approval.Base` / `Sandbox` / `Web` / `row()` like `test_web_ui.py`. One browser per test class, few page loads (CI is already about 20 minutes; aim for under 60 seconds per file). Fail the test on any `pageerror`. In the cloud container Chromium is preinstalled (`chromium.launch()` works); for subprocess tests that launch their own browser, set `PYTHONPATH` to a folder with a `sitecustomize.py` that patches `BrowserType.launch` with `executable_path="/opt/pw-browsers/chromium"`.
- Rerun only failing tests while fixing; run the whole suite once before the PR.
- After editing a file, check no `def` / `function` went missing compared with main (`git diff --stat` plus a grep of definitions).
- **Visual checks:** take screenshots of the changed screens at 1440x900 in both themes and at 390x844, attach them to the PR (or save under `/mnt/project-files/webapp-design/<chunk>-*.png`).
- PR: branch from latest `main`, one PR per chunk, title `T3x: <feature>`, body lists files touched, screenshots, test names, and any hook it wished F0 had.

---

## 4. Chunk F0: Foundation (T35)

**Goal:** no visible change for the user except an empty "Settings" dialog, while giving wave 1 everything it needs. Merge this before starting wave 1.

### 4.1 Page extension points (`webapp/index.html`)

Add near the top of `<head>` (before any other script) a tiny inline script that defines `HO`:

```js
const HO = {
  slots:{}, events:{}, keys:[], data:{},
  slot(name, fn, order=50){ (this.slots[name] ||= []).push({fn, order}); this.slots[name].sort((a,b)=>a.order-b.order) },
  fill(name, ctx={}){ return (this.slots[name]||[]).map(s=>{ try{ return s.fn(ctx)||"" }catch(e){ console.error("slot",name,e); return "" } }).join("") },
  on(name, fn){ (this.events[name] ||= []).push(fn) },
  emit(name, ...a){ for(const fn of this.events[name]||[]){ try{ fn(...a) }catch(e){ console.error("hook",name,e) } } },
  key(combo, label, fn, opts={}){ this.keys.push({combo, label, fn, ...opts}) },
  notify(type, title, body, opts){ /* replaced by app/notify.js; default = old notify() */ },
};
```

A slot or hook that throws must never break `render()` (hence the try/catch). Feature scripts load as plain blocking `<script src>` tags right after this, in a fixed order, then the existing inline core script runs:

```
theme, sidebar, charts, celebrate, logos, bulk, views, export, notify, retry, deadlines, keys
```

Each name gets `/app/<name>.js` and (except `export`) `/app/<name>.css` (`<link>` tags in `<head>`, after the inline `<style>` so they can override). F0 commits every one of these files as a one-line stub comment, so wave 1 chunks only fill files that already exist and never touch the tag list.

**Slots** (insert `HO.fill(...)` calls at exactly these points):

| Slot | Where | ctx |
|---|---|---|
| `side-card` | sidebar, new `<div id="sideCard">` between `#nav` and `#cheer`, filled in `renderSide()` | `{}` |
| `overview-actions` | Overview hero `.row`, after `actionBtns()` | `{}` |
| `overview-after-stats` | Overview, new full-width block between `.stats` and `.ov` (omit the wrapper when empty) | `{}` |
| `overview-side` | Overview `.side-col`, after `upNext()` | `{}` |
| `apps-actions` | Applications hero `.row`, before `selBar()` | `{}` |
| `apps-above-table` | Applications panel, before `tabsBar()` | `{}` |
| `row-lead` | `table()`, first cell, before `<div class="t">` (wrap the cell's content in a flex row only when the slot returns HTML) | `{row, full}` |
| `row-badges` | `table()`, status cell, after the pills | `{row, full}` |
| `row-menu` | `rowMenu()`, before the `<hr>` | `{row, busy}` |
| `help` | end of `vHelp()` | `{}` |
| `settings` | body of the new Settings dialog | `{}` |

**Events** (`HO.emit` calls):

| Event | Fired | Args |
|---|---|---|
| `render` | end of `render()` after binds | `screen` |
| `side` | end of `renderSide()` | none |
| `tracker` | in `setTracker()` | `prevRows, rows` (prev is `[]` on first load or person switch) |
| `person` | end of `switchPerson()` | `name` |
| `run-event` | top of `onEvent()` | `e` |
| `run-end` | in `onEvent()` on `end`, after `loadTracker()` resolves | `S.run` |
| `settings-save` | Settings dialog closed with Save | none |

**Settings dialog:** new sidelink "Settings" (gear icon added to `P`) above "How it works", opening `<dialog class="note wide" id="settingsDlg">` whose body is `HO.fill("settings")`, with Close. Each chunk adds its own `<fieldset>` through the slot and saves on change (localStorage via `localGet/localSet`). Empty state text: "Nothing to set yet."

**History helper:** `HO.history()` returns a cached promise of `GET /api/history`; the cache is cleared on the `tracker` and `person` events.

**Move, don't rewrite:** move the existing theme code (`applyTheme`, the `#theme` click handler, both `:root` token blocks) into `app/theme.js` / `app/theme.css`, and `alertUser` / `notify` / the `#notify` click handler into `app/notify.js`, byte for byte, so A and E own them. The page must look and behave exactly as before. `HO.notify(type,title,body)` default implementation = the old `notify(title, body)`; `alertUser` calls `HO.notify("pause", ...)`, run end calls `HO.notify("run-end", ...)`. Theme script runs at load (it only sets `document.documentElement.dataset.theme`), so there is no flash.

### 4.2 Static files (`web.py`)

GET `/app/<name>.(js|css)`: regex `^/app/[a-z0-9-]+\.(js|css)$`, file must exist directly in `webapp/app/` (no subfolders, `..` impossible by the regex), types `text/javascript; charset=utf-8` / `text/css; charset=utf-8`, `Cache-Control: no-cache` (the auto-updater swaps files under a running page). Host check applies; no token (like the font). Anything else under `/app/` is 404.

### 4.3 Backend route table (`webext.py`, new)

```python
ROUTES = {  # (method, path) -> "module.function"
    ("GET", "/api/history"): "history.handle_get",
    ("POST", "/api/bulk"): "bulk.handle",
    ("GET", "/api/logo"): "logos.handle",
}
class Raw:  # a non-JSON reply (logo bytes)
    def __init__(self, data, ctype, headers=None): ...
def dispatch(web, method, path, name, args):  # imports the module lazily
```

Handlers are called as `fn(web, name, args)` where `web` is the `web` module (so they can use `web.folder`, `web.tracker`, `web.check_idle`, `web.LOCK`, `web.needs_approval`, `csvstore`) and `args` is the JSON body (POST) or the parsed query dict (GET). Return a dict (sent as JSON 200) or `Raw`. `ValueError` -> 400, `KeyError` -> 404, same as today. In `do_GET` / `do_POST`, after the token check and before the final 404, one line each: `if (m, u.path) in webext.ROUTES: return self._reply(webext.dispatch(...))`. F0 ships `bulk.py` and `logos.py` as stubs whose handler raises `ValueError("Not available yet.")`.

### 4.4 Status history (`history.py`, new)

Why a side file and not a column: a `status_at` column stamped on save would change `apply.py`'s tracker bytes and break `UnchangedWhenOffTests`, and would need edits in apply.py, tracker_review.py and the importer. A file the **web app** keeps by watching the tracker needs no change to any run code.

- File: `<person folder>/status_history.json` (`profiles/<name>/` is ignored; add `status_history.json` to `.gitignore` for the old root layout).
- Shape: `{"version": 1, "first_sent": "YYYY-MM-DD" | null, "jobs": {url: {"seen": date, "status": s, "changed": date, "sent": date | null, "approx": bool}}}`.
- `observe(folder, rows, today=None)`: for each row, new URL -> `seen = found or today`; status differs from the stored one -> `changed = today`; first time a row is in `SENT` -> `sent = today`, except on a job's **first observation** where it is already sent: `sent = found if valid else today`, `approx = true` (covers imported rows and everything sent before this feature). `first_sent` = set the first time any job gets a non-approx `sent` and is never cleared. URLs that left the tracker are kept (a chart of the past shouldn't shrink).
- Atomic write (temp file + `os.replace`), same lock as `web.LOCK`; an unreadable history file is renamed to `status_history.bad-<time>.json` and rebuilt, never crashes the page.
- `handle_get(web, name, args)`: loads the tracker (`csvstore.load_rows`), calls `observe`, returns the file contents. **Not** called from `tracker()`, so the `/api/tracker` reply stays byte-identical.
- Known limit: a status change made while the web app is closed is dated the day the app next opens. Fine for weekly charts; say so in the chart's footnote.

### 4.5 Closing date column

- `csvstore.USER_COLS` gains `"closes"` (YYYY-MM-DD or empty). Existing trackers don't get the column until someone sets a date.
- `web.annotate()` accepts `closes`: must match `^\d{4}-\d{2}-\d{2}$` and be a real date, or `""` to clear; error text "Use a date like 2027-01-15."; `/api/annotate` passes `body.get("closes")`.

### 4.6 Tests (`test_web_foundation.py`, `test_history.py`)

- Page loads with no `pageerror`; every `/app/*.js|css` linked from `index.html` returns 200 with the right type; `/app/../web.py`, `/app/x.py`, `/app/sub/x.js` return 404/403.
- With `page.evaluate`, register a test slot for every slot name, call `render()` / `renderSide()`, and check each slot's HTML shows at its spot (visit Overview, Applications, Help, a row menu, Settings). A slot that throws doesn't break the page.
- Settings dialog opens and shows the empty text.
- `/api/history`: backfill marks pre-sent rows `approx`; a status change to `submitted` after first observation sets `sent` to today and `first_sent`; a removed row stays; a broken file is set aside and rebuilt.
- `/api/annotate` with `closes`: good date saved, bad date 400, `""` clears; a run's save doesn't undo it (same pattern as `test_my_notes.py`).
- Existing `test_web_ui.py`, `test_approval.py`, `test_my_notes.py`, `test_web_speed.py` still pass (theme and notify moved byte for byte).

### 4.7 Acceptance

Screens look identical to main in both themes (compare screenshots). All tests green. `index.html` grows by roughly 60 lines; no feature logic in it.

### 4.8 Prompt (F0)

```
You are building chunk F0 (Foundation, T35) of HandsOff's visual + QOL plan.
Repo: knietoagomez-blip/autoapply. Read CLAUDE.md, then docs/plans/visual-qol-plan.md
sections 1, 2, 3 and 4 in full. Build exactly section 4: the HO hook object, slots, events,
Settings dialog, /app/ static route, webext.py route table with bulk.py and logos.py stubs,
history.py + /api/history, the "closes" user column in csvstore + /api/annotate, and the
stub files webapp/app/<name>.js|css for all 12 names in the listed order. Move the theme
and notification code out of index.html byte for byte. The page must look and behave exactly
as on main. Do not build any wave 1 feature. Do not touch workday.py, apply.py or find_jobs.py.
Write test_web_foundation.py and test_history.py, run them plus test_web_ui.py, test_approval.py,
test_my_notes.py, test_web_speed.py, test_status_list.py, then the full suite once. Branch from
main, open one PR titled "T35: web app foundation for visual + QOL work", with before/after
screenshots showing no visible change except the Settings link.
```

---

## 5. Chunk A: Full-app theme + sidebar card (T36)

### Theme

- Three choices: **System** (default for new users), **Light**, **Dark**. Settings fieldset "Appearance" (radio group) plus the existing sidelink, which becomes a one-click toggle between light and dark showing the current mode ("Dark mode" / "Light mode").
- `localStorage aa_theme`: old values `"light"` / `"dark"` keep meaning what the user chose; missing = `"system"`. System follows `matchMedia("(prefers-color-scheme: dark)")` live (listen for `change`).
- **Dark now includes the sidebar.** New sidebar tokens under `:root` (dark) and `:root[data-theme="light"]` (cream, unchanged look). Suggested dark sidebar: `--side:#17161a; --side-ink:#ece9e4; --side-muted:#9b97a1; --side-line:#2a282f; --side-on:#2a2024; --side-accent:#ef837b; --side-card:#1f1d23; --side-menu:#1f1d23; --side-hover:rgba(255,255,255,.05)`. Light keeps `#efebe3` etc, with `--side-card:#e6e5d8; --side-menu:#fbf9f5; --side-hover:rgba(0,0,0,.04)`.
- Replace the hard-coded sidebar colors (`.cheer`, `.who .menu`, `nav button:hover`, `.who>summary:hover`, `nav .n.hot` text) with these tokens. That is the `/* sidebar */` CSS block, which A owns.
- The wordmark's ink (`--brand-ink: var(--side-ink)`) and the logo masks follow automatically; check the "Hands" part stays readable on the dark sidebar.
- Contrast: body text 4.5:1 and muted text 4.5:1 on its own background in both themes (check with a small script or devtools; list the ratios in the PR).
- Expose `HO.theme = {get(), set(mode), toggle()}` for chunk G's `t` shortcut.

### Sidebar card ("This week")

Goes in slot `side-card`, between nav and the cheer card, filling the gap in the screenshot. Content, top to bottom:

1. Eyebrow "This week" and a small progress ring: applications sent this week (from `HO.history()`: jobs with `sent` in the current Monday to Sunday week, `approx` ones counted too) out of a **weekly goal** (Settings: "Weekly goal", 1 to 50, default 5, per person `aa_goal_<person>`). Text: "3 of 5 sent".
2. Streak: consecutive days, ending today or yesterday, with at least one `sent` (not `approx`). "4-day streak" with a small flame-free dot row of the last 7 days (filled = sent that day). 0 = "Start a streak today."
3. Next: when a run is going, "Running now" or "Needs you" (links to Live run); else the first of `bestNew()` as "Next: Firm, Role" (click = apply to that one, disabled during a run); none = "Nothing queued" linking to Discover.
4. Only if `HO.data.closingSoon` (set by chunk F) is a non-empty array: "2 closing this week" linking to Applications with the right search.

Rules: rerender on the `side` event; reads `HO.history()` asynchronously and shows a quiet placeholder until it arrives; hidden under 900px like `.cheer`; no overlap with the cheer card at 1280x720 (the sidebar scrolls, but the card should fit: keep it under about 230px tall); both themes.

### Tests (`test_web_theme.py`)

Theme: switching to Dark sets `data-theme="dark"` and the sidebar background is the dark token; System follows `page.emulate_media(color_scheme=...)`; choice survives reload; old `aa_theme=light` still opens light. Card: with history fixtures (rows sent today and yesterday) shows "2 of 5 sent" and "2-day streak"; goal change updates it; hidden at 800px width.

### Prompt (A)

```
You are building chunk A (T36: full-app theme + sidebar "This week" card) of HandsOff's plan.
Repo: knietoagomez-blip/autoapply, branch from main AFTER the F0 foundation PR is merged.
Read CLAUDE.md, then docs/plans/visual-qol-plan.md sections 1 to 4 (to know the HO hooks)
and section 5 (your spec). Work only in webapp/app/theme.js/.css, webapp/app/sidebar.js/.css,
test_web_theme.py, plus the /* sidebar */ CSS block and the #theme sidelink in index.html.
Use the HO slots/events/settings from F0; if one is missing, say so in the PR instead of
editing other parts of index.html. Check text contrast in both themes and list the ratios.
Attach screenshots of Overview in light, dark and system-dark at 1440x900, and 390x844.
Run test_web_theme.py, test_web_ui.py, test_web_foundation.py, then the full suite once.
One PR titled "T36: full-app dark/light theme and sidebar This week card".
```

---

## 6. Chunk B: Charts + first-application celebration (T37)

### Charts

Hand-built inline SVG (no library: offline, and the page has no build step). If the thread has the `dataviz` skill, load it first for color and axis guidance.

1. **Applications over time** (slot `overview-after-stats`, left, about 2/3 width): last 12 weeks, one bar per week = jobs whose `sent` date falls in it (`HO.history()`), plus a thin line or dots for jobs **found** that week (`found` column) so the user sees discovery vs. applying. Y axis 0 to max with 3 gridlines, week labels like "Nov 23" every other week, today's week highlighted. Bars `--ok`, found line `--info`. Hover/focus a bar: tooltip "Week of Nov 23: 4 sent, 11 found". Footnote in muted text: "Sent dates are when HandsOff first saw the status. Imported and older jobs use the date found."
2. **Status breakdown** (same row, right, 1/3 width): one 100% horizontal stacked bar, segments in the pill colors (To apply, At review, Sent = submitted + submitted? + check, Interviewing flag counted separately below, Needs a hand, Skipped, plus Needs review / Ineligible in approval mode), with a legend of label + count + percent. Clicking a legend item goes to Applications with that tab (`S.filter`).
3. This replaces the current `appliedCard()` in the side column (it shows the same counts as bars). B deletes `appliedCard()`, its CSS and its call; the "jobs applied to" total moves into the breakdown header ("12 applications sent").

Rules: SVG has `role="img"` and an `aria-label` summary, plus a visually hidden `<table>` with the same numbers. Colors only from tokens, readable in both themes. Empty states: no sent jobs yet = "Your chart starts with your first application." with the found line still drawn; empty tracker = the whole row hidden. The row stacks to one column under 1000px. Charts must not slow `render()`: compute from `S.rows` plus the cached history, and redraw when the history promise resolves (only if still on Overview).

### Celebration

- Trigger: `history.first_sent` is set, it is within the last 3 days, and `localStorage aa_celebrated_<person>` is not set. Checked on the `tracker` event and on load. Then set the flag. A person who had sent jobs before this feature shipped never gets a surprise (those are `approx`, so `first_sent` stays null until a real new one).
- Effect: full-window `<canvas>` overlay, `pointer-events:none`, about 120 confetti pieces in the brand coral, `--ok`, `--info`, `--warn`, 2.5 seconds, then removed. Plus a card-style toast: "First application sent. That's a big one." (no em dash). Optional extra milestones at 10, 25 and 50 sent: toast only, flag `aa_milestone_<person>_<n>`.
- `prefers-reduced-motion`: no canvas, just the toast. Never fires during a test unless the fixture asks (tests set the flag).
- Settings fieldset "Celebrations: on/off" (default on).

### Tests (`test_web_charts.py`)

Fixture tracker with sent rows across 3 weeks and a history file: 12 bars, the right heights for 3 weeks, tooltip text on focus, legend counts match `S.counts`, legend click lands on the right tab, `appliedCard` gone, hidden table present. Celebration: `first_sent` today + no flag = canvas appears once and the flag is set; reload = no canvas; reduced motion (`emulate_media(reduced_motion="reduce")`) = toast only; `approx`-only history = nothing.

### Prompt (B)

```
You are building chunk B (T37: Overview charts + first-application celebration) of HandsOff's plan.
Repo: knietoagomez-blip/autoapply, branch from main AFTER the F0 foundation PR is merged.
Read CLAUDE.md, then docs/plans/visual-qol-plan.md sections 1 to 4 and section 6 (your spec).
Load the dataviz skill first if you have it. Work only in webapp/app/charts.js/.css,
webapp/app/celebrate.js/.css, test_web_charts.py, and delete appliedCard() (function, CSS,
call in vOverview) from index.html. No chart library, inline SVG only, tokens only, both themes.
Use HO.history() for sent dates. Attach Overview screenshots in both themes at 1440x900 and
390x844, plus one frame of the confetti. Run test_web_charts.py, test_web_ui.py,
test_web_foundation.py, then the full suite once. One PR titled "T37: Overview charts and a
first-application celebration".
```

---

## 7. Chunk C: Firm logos (T38)

### Privacy design (the important part)

- **Every row gets a monogram tile**: first letter(s) of the firm name (`"Goldman Sachs"` -> `GS`, `"Truist"` -> `T`), background from a fixed hash of the normalized firm name into 8 token colors. The tile remains visible if a real icon is unavailable.
- **Real icons are on by default**: Settings fieldset "Firm logos" is checked unless `localStorage aa_logos=0`. It can be disabled there. When enabled, the local server fetches the firm's own site icon, contacting only that firm's web address; nothing about the user is sent.
- **No third-party logo services** (Clearbit, Google s2 favicons, DuckDuckGo icons, logo.dev...). They would receive the full list of firms a person is applying to. Only the firm's own domain is ever contacted.
- **The page never fetches from outside.** It asks `web.py` (`GET /api/logo?firm=<name>&token=...`, `token` in the query because `<img>` can't send headers); `web.py` does the fetch and caches it.

### Backend (`logos.py`, fills the F0 stub)

- `domain_for(firm, url)`: 1) `firm_domains.yaml` (committed, curated: firm name -> domain, seeded with every firm in `firms.watchlist.yaml` and `ATS_MAP.md` plus the big banks, about 60 entries; names normalized the same way as `firm_limits.py`); 2) else the posting URL's host **only if it is not a job-board/ATS host** (deny list: linkedin, myworkdayjobs / myworkdaysite, greenhouse, lever, icims, taleo, oraclecloud, successfactors, smartrecruiters, jobvite, workable, ashbyhq, phenompeople, brassring, ultipro, adp, paylocity, eightfold, avature) reduced to its registrable domain (last two labels; last three for `co.uk`-style); 3) else none (monogram).
- Fetch order: `https://<domain>/apple-touch-icon.png`, then `https://<domain>/favicon.ico`. Rules: HTTPS only; up to 3 redirects and every hop must stay HTTPS and on the same registrable domain or a `www.` of it; 5 s timeout; 256 KB cap (stream and stop); no cookies; `User-Agent: HandsOff/1.0`; no `Referer`; accepted types PNG, ICO, JPEG, GIF, WebP checked by **magic bytes**, not the header; **SVG refused** (it can carry script). Resolve the host and refuse private, loopback and link-local addresses (no SSRF into the local network).
- Cache: `logo-cache/<sha1(domain)>.<ext>` at the repo root (add `logo-cache/` to `.gitignore`), shared by every profile because a firm's logo isn't personal. Misses cached as `<sha1>.miss` for 7 days. Hits kept 30 days. Total cache capped at 20 MB (oldest removed).
- `handle(web, name, args)`: `firm` required; with `fetch=0` (or opt-in off) returns only what is already cached, else 404, so turning the option off stops all requests immediately. Returns `webext.Raw(bytes, type, {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})`. At most 4 fetches running at once (a semaphore) so a 400-row table doesn't open 400 connections.

### Page (`app/logos.js/.css`)

Slot `row-lead`: a 28x28 rounded tile (monogram). With logos on, an `<img loading="lazy" decoding="async" alt="">` on top that replaces the monogram when it loads and is removed on error (monogram stays). One request per distinct firm per page load (dedupe in a `Map`). Also used in the "A few good fits" and Up next cards if a later hook allows; not required.

### Tests (`test_logos.py`)

Pure: monogram letters, color stability, `domain_for` (curated hit, own-site host, ATS host refused, LinkedIn refused, `co.uk`). Fetch with a local HTTPS-less stub server patched in (no internet in CI): size cap, SVG refused, wrong magic refused, redirect to another domain refused, private-IP refused, miss cached, cache served with `fetch=0`. Page: logos off = zero `/api/logo` requests (`page.on("request")`); on = one request per firm; broken image falls back to the monogram.

### Prompt (C)

```
You are building chunk C (T38: firm logos in job rows) of HandsOff's plan.
Repo: knietoagomez-blip/autoapply, branch from main AFTER the F0 foundation PR is merged.
Read CLAUDE.md, then docs/plans/visual-qol-plan.md sections 1 to 4 and section 7 (your spec).
The privacy rules in 7 are requirements: monograms by default, real logos opt-in, only the
firm's own domain is ever contacted, by web.py not the page, no third-party logo services,
no SVG, no private IPs. Work only in logos.py (replace the F0 stub), firm_domains.yaml,
webapp/app/logos.js/.css, test_logos.py and one .gitignore line (logo-cache/). Tests must not
use the internet. Attach Applications screenshots (monograms, and logos on) in both themes.
Run test_logos.py, test_web_ui.py, test_web_speed.py (400 rows must stay fast), then the full
suite once. One PR titled "T38: firm logos (local monograms, opt-in site icons)".
```

---

## 8. Chunk D: Tracker tools: bulk actions, saved filters, CSV export (T39)

### Bulk actions (`bulk.py` + `app/bulk.js`)

- Applications page, slot `apps-actions`: when 1 or more rows are ticked, show "Skip", "Mark sent", "Retry later" next to the existing "Apply to N selected". In approval mode the core already has Mark skipped, so D shows only "Mark sent" and "Retry later" there.
- `POST /api/bulk {urls, action}` with `action` in `skip | sent | retry | restore`:
  - Refused while a run is going for that person (`web.check_idle`), and done under `web.LOCK`.
  - `skip` -> `skipped`; `sent` -> `submitted`; `retry` -> `retry_later`. Rows in `SENT` are refused for `skip` / `retry` ("may already be sent"); unknown URLs refused ("not in the tracker").
  - Approval mode: `skip` goes through `approval.mark(rows, urls, "skipped")`; `retry` is allowed only for rows that are approved (keeps `approved_at`), else refused "Approve it first"; `sent` clears nothing.
  - Reply: `{**web.tracker(name), "done": n, "refused": [{url, why}], "undo": [{url, status, approved_at}]}`.
  - `restore {items: undo}`: puts back each listed status only where the row still has the status the bulk action set (so it never undoes a later change).
- Toast after a bulk change: "4 marked sent. Undo" (Undo button in the toast for 8 seconds; F0's `toast` is text-only, so bulk.js shows its own small toast element). "Mark sent" asks first with `confirm()`-free inline confirm (a second click on "Mark 4 as sent?"), since alerts block tests and feel heavy.
- Selection clears after a successful action.

### Saved filters (`app/views.js`)

- A "view" = `{name, filter, q, sort}` (the existing `S.filter`, `S.q`, `S.sort`).
- Slot `apps-above-table`: a row of chips: saved views, then "+ Save this view". Click a chip = apply it (and highlight it while the state matches). Each chip has a small remove button (keyboard reachable, `aria-label="Remove view NAME"`). Save asks for a name inline (max 40 characters, unique per person, max 12 views).
- Stored per person in `localStorage aa_views_<person>` (JSON, try/catch, survives bad JSON by resetting). Also remember the last filter, search and sort per person (`aa_last_<person>`), restored on `person` event and load.
- First-time presets when the person has none: "Front office to apply" (filter `new`, sort `desk`), "Needs a hand" (filter `attn`), "Sent" (filter `submitted`). Removable.
- These are browser-only conveniences (each computer remembers its own). Say so in the Save tooltip.

### CSV export (`app/export.js`)

- Button "Export CSV" in slot `apps-actions` with a small menu: "This view (N jobs)" = `filtered()`, "Everything (M jobs)" = `S.rows`.
- Built in the page (no server change, works offline): columns `firm, title, location, desk, status, status_label, interviewing, posted, found, sent_on (from history if loaded), closes, url, notes, my_notes`. UTF-8 with BOM (Excel), CRLF, RFC 4180 quoting.
- **Formula injection guard:** any cell starting with `=`, `+`, `-`, `@`, tab or carriage return gets a leading `'`. Titles and firms come from scraped postings, so this matters when the file is opened in Excel or Sheets.
- File name `handsoff-<profile label>-<YYYY-MM-DD>.csv` with the label reduced to `[a-z0-9-]`.
- Export works during a run (read-only).

### Tests (`test_web_bulk.py`)

Bulk: skip / sent / retry change the right rows on disk; SENT rows refused for skip; refused during a run; approval mode rules; undo restores only untouched rows; selection cleared. Views: save, apply, remove, presets on first use, survives reload, per person. Export: `page.expect_download()`, parse the CSV, check header, row count for "This view", the `'=` guard, BOM.

### Prompt (D)

```
You are building chunk D (T39: tracker tools: bulk skip / mark sent / retry later, saved
filters, CSV export) of HandsOff's plan. Repo: knietoagomez-blip/autoapply, branch from main
AFTER the F0 foundation PR is merged. Read CLAUDE.md, approval.py, then
docs/plans/visual-qol-plan.md sections 1 to 4 and section 8 (your spec). Work only in bulk.py
(replace the F0 stub), webapp/app/bulk.js/.css, webapp/app/views.js/.css, webapp/app/export.js
and test_web_bulk.py. Do not edit index.html or web.py; use the HO slots and webext route.
Respect approval mode exactly as section 8 says. Guard CSV cells against formula injection.
Attach Applications screenshots with rows ticked, the views row, and the export menu, both themes.
Run test_web_bulk.py, test_web_ui.py, test_approval.py, then the full suite once.
One PR titled "T39: bulk actions, saved filters and CSV export".
```

---

## 9. Chunk E: Desktop alerts + one-click retry (T40)

### Alerts (`app/notify.js`, which F0 filled with the old code)

- Settings fieldset "Desktop alerts": a "Turn on" button when permission is `default` (same as the bell), a note when `denied` ("Alerts are blocked. Allow them for 127.0.0.1 in your browser's site settings."), and checkboxes per type, all on by default: **Needs you** (`pause`), **Run finished** (`run-end`), **Needs a hand after a run** (part of run-end), **Closing soon** (`deadline`, used by chunk F).
- `HO.notify(type, title, body, {screen})`: skips types turned off; shows a desktop notification when the tab is hidden **or** the window isn't focused (`!document.hasFocus()`); always also shows the in-page toast when visible; `tag` per type + person so repeats replace instead of stacking; clicking the notification focuses the window and goes to `screen` (Live run for pause, Applications "Needs a hand" tab for attention results).
- Run finished text: "Run finished for Alex: 5 done, 2 need a hand." from `S.run.results` (count statuses in `ATTN`). If any need a hand, the click goes to the Needs a hand tab.
- Keep the title flash ("● Needs you · HandsOff") as the fallback when notifications are off or denied.
- The bell keeps its job (ask permission) and opens Settings at the alerts fieldset once permission is decided.

### One-click retry (`app/retry.js`)

- Which rows: status `error` or `retry_later`, and `canApply(row)` (approval mode). **Not** `manual` (those are things a person must do: assessments, full-time, odd forms; the run already said so), and never `submitted?` / `check` (may already be sent).
- Overview, slot `overview-actions`: "Retry 3" button (only when there are any, disabled during a run) with tooltip "Try the jobs that hit an error or asked to come back later". Applications, slot `apps-actions`: the same button (replacing the core "Retry N later" button, which E removes from `vApps()` and `bindActions()`).
- Click: inline confirm "Retry 3 jobs? Chrome opens and stops on each review page." then `begin("/api/apply", {urls})` with up to 25 URLs, oldest `found` first; if more, the toast says "25 started, 7 more next time".
- Row menu (slot `row-menu`): "Try again" on error / retry_later rows = the same with one URL.
- `manual` rows get "Open posting" emphasis in the Needs a hand tab only through existing UI; no change.

### Tests (`test_web_alerts.py`)

Init script replaces `window.Notification` with a recorder (permission "granted") and lets the test set `document.hidden` / `hasFocus`. Pause event (stand-in run via `OVERRIDE_CMD` printing a "press Enter" prompt, as `test_web_speed.py` does) -> one "Needs you" notification; type off -> none; run end with 2 error results -> body mentions "2 need a hand"; visible + focused -> toast only. Retry: button counts only error/retry_later, excludes manual and SENT; click sends the right URLs (capture with `OVERRIDE_CMD`); disabled during a run; cap at 25; approval mode skips unapproved rows; old `#retry` button gone.

### Prompt (E)

```
You are building chunk E (T40: desktop alerts + one-click retry of "needs a hand" jobs) of
HandsOff's plan. Repo: knietoagomez-blip/autoapply, branch from main AFTER the F0 foundation PR
is merged. Read CLAUDE.md, then docs/plans/visual-qol-plan.md sections 1 to 4 and section 9
(your spec). Work only in webapp/app/notify.js/.css, webapp/app/retry.js/.css,
test_web_alerts.py, and remove the old #retry button from vApps() and bindActions() in
index.html. Retry only error and retry_later rows, never manual or possibly-sent ones. Never add
--auto-submit. Tests must stub window.Notification. Attach screenshots of the alerts settings and
the Retry button on Overview and Applications, both themes. Run test_web_alerts.py,
test_web_ui.py, test_web_speed.py, then the full suite once. One PR titled "T40: desktop alerts
and one-click retry".
```

---

## 10. Chunk F: Closing dates and reminders (T41)

### Finding dates (`deadlines.py` + one call in `find_jobs.py`)

- `find_close_date(text, posted="", today=None) -> "YYYY-MM-DD" | ""`. Looks for a date near phrases like "apply by", "application deadline", "deadline to apply", "applications close", "applications are due", "closing date", "posting end date", "accepting applications until", "open until". Date forms: `January 15, 2027`, `Jan 15 2027`, `15 January 2027`, `1/15/2027`, `01/15/27`, `2027-01-15`; month and day without a year = the next such date after `posted` (or today).
- Ignore dates near "start date", "program begins", "graduation", "class of", "summer 2027" ranges, "posted on". Reject results in the past (more than 1 day) or more than 400 days ahead. Return the earliest valid one.
- `find_jobs.py`: where new rows are built (`rows.append({...})` in `add_to_tracker`), add `closes` **only when a date was found** (`**({"closes": d} if d else {})`), using `j.get("desc")` before it's dropped. Rows without a date get no key, so trackers and `test_discovery`'s byte comparison don't change for postings without deadlines.
- Never overwrite: `closes` is a person-owned column, so the user's own date always wins on existing rows.

### Page (`app/deadlines.js/.css`)

- Slot `row-badges`: for rows not in `SENT` / `skipped` / `ineligible` with `closes`: "Closes Dec 4" pill; `--warn` if 7 days or less, `--bad` if 2 days or less ("Closes tomorrow" / "Closes today"); past = muted "Closed Nov 30?" (the posting may still be open; the question mark says so).
- Slot `row-menu`: "Set closing date" / "Change closing date" opens a small dialog (created by deadlines.js) with `<input type="date">`, Save, Clear; saves with `/api/annotate {url, closes}` (allowed during runs, like notes).
- Slot `overview-side`: "Closing soon" card: unsent rows closing in the next 14 days, soonest first, max 5, each with firm, role, "in 3 days" and an Apply button (disabled during a run). Hidden when empty.
- Publishes `HO.data.closingSoon = [rows closing in 7 days]` on each `tracker` event (used by chunk A's sidebar card).
- Reminder: once per day per person (`aa_deadline_ping_<person>` = date), if any unsent rows close within 3 days: `HO.notify("deadline", "2 postings close soon", "Citi, Lazard: by Dec 4", {screen: "apps"})`.
- No closing date known is the normal case; nothing is shown then (no guessing from the posted date).

### Tests (`test_deadlines.py`)

Pure parser table (20+ cases, including start-date traps and year roll-over). find_jobs: a LinkedIn stub description with "Apply by January 15, 2027" gets `closes`; without it, the row has no `closes` key (and the existing discovery comparison stays green). Page: badges and colors at 10 / 5 / 1 / -1 days (use `page.clock`), set and clear via the dialog, Closing soon card order, `HO.data.closingSoon`, one reminder per day (stub Notification).

### Prompt (F)

```
You are building chunk F (T41: closing dates and reminders) of HandsOff's plan.
Repo: knietoagomez-blip/autoapply, branch from main AFTER the F0 foundation PR is merged.
Read CLAUDE.md, then docs/plans/visual-qol-plan.md sections 1 to 4 and section 10 (your spec).
Work only in deadlines.py, webapp/app/deadlines.js/.css, test_deadlines.py, and add exactly one
call in find_jobs.py's add_to_tracker that sets "closes" only when a date was found (no key
otherwise: test_discovery compares tracker bytes with older code). Do not touch workday.py.
Use HO.notify("deadline", ...) for the daily reminder. Attach screenshots of row badges, the
date dialog and the Closing soon card, both themes. Run test_deadlines.py, test_discovery.py,
test_web_ui.py, then the full suite once. One PR titled "T41: closing dates and reminders".
```

---

## 11. Chunk G: Keyboard shortcuts (T42)

### Keys (`app/keys.js/.css`)

| Keys | Does |
|---|---|
| `?` | Open the shortcuts sheet |
| `/` or Cmd/Ctrl+K | Focus search (Cmd/Ctrl+K already exists in core; keep it) |
| `g` then `o` / `a` / `d` / `r` / `p` | Go to Overview / Applications / Discover / Live run / Profile |
| `j` / `k` | Next / previous job row (visible focus ring, scrolls into view) |
| `x` | Tick / untick the focused row |
| `Enter` or `o` | Open the focused row's posting in a new tab |
| `m` | Open the focused row's ⋯ menu |
| `n` | Note on the focused row |
| `i` | Toggle Interviewing on the focused row |
| `1` to `7` | Switch tab (All, To apply, At review, ...) on Overview / Applications |
| `t` | Toggle light/dark (`HO.theme.toggle()` if chunk A is in, else nothing) |
| `c` | Continue the run when it needs you (exactly what the Continue button does) |
| `Esc` | Close menus and dialogs, clear row focus |

- Ignore keys while typing (input, textarea, select, contenteditable), while a `<dialog>` is open (except Esc), and with Ctrl / Alt / Meta held (except the existing Cmd/Ctrl+K). `g` sequences time out after 1.2 s.
- Other chunks register their own keys with `HO.key(...)` (for example D could add `e` for export); the sheet lists every registered key, grouped, so it stays true as features land.
- Row focus survives re-renders by URL (`data-u` / row URL), not by index. Rows get `aria-selected` on focus; the sheet is a `<dialog>` with a proper heading and a two-column `<dl>`.
- Add a "Keyboard shortcuts" line to `vHelp()` via slot `help`, and a small "?" hint in the footer is optional.
- `c` must never press Submit on a job site: it only sends the same Continue the page button sends (newline to stdin), which never submits.

### Tests (`test_web_keys.py`)

`g a` goes to Applications; `/` focuses search; typing `g` inside search does nothing; `j j x` ticks the second row; `Enter` opens a popup with the posting URL (`expect_popup`); `?` lists keys including one registered by a test script; `Esc` closes; focus stays on the same job after a status change re-renders.

### Prompt (G)

```
You are building chunk G (T42: keyboard shortcuts) of HandsOff's plan.
Repo: knietoagomez-blip/autoapply, branch from main AFTER the F0 foundation PR is merged.
Read CLAUDE.md, then docs/plans/visual-qol-plan.md sections 1 to 4 and section 11 (your spec).
Work only in webapp/app/keys.js/.css and test_web_keys.py; use HO.key, HO.on("render") and the
help slot. Do not edit index.html. Keys must do nothing while typing or with a dialog open.
Attach a screenshot of the shortcuts sheet in both themes and of a focused row. Run
test_web_keys.py, test_web_ui.py, then the full suite once. One PR titled "T42: keyboard shortcuts".
```

---

## 12. Chunk H: Docs and roadmap (T43, after wave 1)

- `START_HERE.md`: a "Web app extras" section: theme, This week card and weekly goal, charts (and what "sent date" means), firm logos (off by default, what turning it on sends), bulk actions and Undo, saved views (stored in this browser), CSV export, alerts and how to allow them on macOS/Windows, Retry (which statuses), closing dates (found automatically or set by hand), shortcuts table.
- `README.md`: one paragraph and the shortcut list.
- `CLAUDE.md`: Files table rows for `webext.py`, `history.py`, `bulk.py`, `logos.py`, `deadlines.py`, `firm_domains.yaml`, `webapp/app/`; the web app paragraph gets the HO hook model ("feature code goes in webapp/app/<name>.js; add a slot to HO instead of editing screens"); `closes` in the tracker columns; `logo-cache/` and `status_history.json` in the per-person / ignored lists.
- Issue #3: add T35 to T43 under a "Web app: visual + QOL" heading, ticked with PR numbers.
- Refresh screenshots in `/mnt/project-files/webapp-design/`.

### Prompt (H)

```
You are doing chunk H (T43: docs and roadmap) of HandsOff's visual + QOL plan, after chunks
F0 and A to G are merged. Repo: knietoagomez-blip/autoapply. Read CLAUDE.md and
docs/plans/visual-qol-plan.md section 12, then the merged code for each chunk. Update
START_HERE.md, README.md and CLAUDE.md as listed (no em dashes, "the user" not "her"), and
issue #3 with T35 to T43 and their PR numbers. Run test_status_list.py and the full suite once.
One PR titled "T43: docs for the web app visual + QOL features".
```

---

## 13. Data and privacy summary

| Feature | Where data lives | Leaves the computer? |
|---|---|---|
| Theme, goal, saved views, last filter, alert prefs, celebration flags | Browser `localStorage` (`aa_*`), per computer | No |
| Status history (sent dates) | `profiles/<name>/status_history.json` (ignored by git) | No |
| Closing dates | `closes` column in the person's `tracker.csv` (ignored by git) | No |
| CSV export | File the user saves | Only if the user shares it. Formula-injection guard applied |
| Notifications | OS notification center | No (local Notification API, no push service) |
| Firm logos disabled | Monograms drawn in the page | No |
| Firm logos enabled (default) | `logo-cache/` at the repo root (ignored by git, shared, not personal) | A request to each **firm's own website** for its icon, from `web.py`, with no cookies, no referrer, no profile data. The firm's server can see that this IP fetched its icon. |

Nothing new is sent to Apify, Firecrawl, GitHub or any logo/analytics service. No new secrets.

---

## 14. Risks and how the plan handles them

| Risk | Mitigation |
|---|---|
| Parallel edits to `index.html` conflict | F0 adds all slots, script tags and stub files first; wave 1 owns separate files; exceptions are named and disjoint (sidebar CSS = A, `appliedCard` = B, `#retry` = E) |
| Byte-comparison tests (`UnchangedWhenOffTests`, `test_discovery`) break | No status stamping in the tracker; history is a side file read through its own endpoint; `closes` only added when found; `/api/tracker` reply unchanged |
| A hook throws and blanks the page | `HO.fill` / `HO.emit` catch per hook; tests fail on `pageerror` |
| Script load order (features load before core) | Feature files only register at load; they read globals inside callbacks. Theme is the only load-time DOM write (one attribute) |
| Auto-update leaves an old cached `app/*.js` with a new `index.html` | `Cache-Control: no-cache` on `/app/`; update already reloads the page |
| Logo fetching = SSRF or tracking | Curated / own-domain only, ATS deny list, HTTPS, same-domain redirects, private IPs refused, size and type caps, no SVG, opt-in, server-side, cached |
| CSV opened in Excel runs a formula | Leading `'` on risky cells |
| Notification spam | Per-type toggles, `tag` replaces repeats, deadline ping once a day |
| "Retry" re-runs something that needs a person or may be sent | Only `error` / `retry_later`, approval re-checked by `apply.py`, review page stop unchanged, never `--auto-submit` |
| Charts wrong for old data | Backfilled rows marked `approx`, footnote explains dates; celebration ignores `approx` |
| CI time grows | One browser per test class, small fixtures, target under 60 s per new file (about 7 minutes total) |
| Performance with hundreds of rows | Slots return strings (no per-row DOM work), logos lazy and deduped per firm, charts computed once per render from cached history; `test_web_speed.py` 400-row case must stay green |
| Jeremy's Workday work | No chunk touches `workday.py`; only F touches `find_jobs.py`, in one line |

---

## 15. Order and timing

1. F0 alone. Review it closely: every other chunk builds on its hooks. About half a day of Sonnet work.
2. A to G together, each in its own thread, each branching from main after F0 merges. Merge in any order; rebase on main before merging if CI is stale. If two PRs both need a new slot, merge one, then the other adds its slot on top.
3. H after the last of A to G.

Suggested merge order when several are ready at once (lowest risk first): G, D, E, F, B, A, C.

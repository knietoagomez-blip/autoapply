# HandsOff: Top 10 upgrades plan (Claude threads)

Written Nov 28, 2026 against main at `648ee42` (after PR 78, the Mac beta launcher). Plan only: no feature code is in this PR.
Source: the brainstorm doc "HandsOff brainstorm: upgrades and risks" (https://claude.ai/artifact/RYBV5wBfzytLdvxLTFKEJz), Top 10 table.
The owner picked **#1, #2, #3, #5, #6, #7, #8, #9, #10** for Claude. #4 (import from the old folder) goes to Codex with nine other tasks: `/mnt/project-files/handoff/codex-handoff-2026-11-28.md`.

Seven chunks, each its own thread, branch and PR. Opus wrote this plan and reviews each PR; Sonnet executes unless the chunk says Opus.

| Chunk | Title | Top 10 | Model | Size | Can start |
|---|---|---|---|---|---|
| CI | Test gate before every beta release | #1 | Sonnet | S | now |
| Q | Clean quit and /api/ping (server side) | #6 (Python half) | Sonnet | S | now |
| L | Launcher safety: signing, health check, rollback, pinned envs | #2, #3, #5, #6 (Swift half), #9 (launcher log) | **Opus** | M | now (merge after CI) |
| F | "What I filled" sheet at the review pause | #7 | Sonnet | M | now |
| N | Learn this answer | #8 | Sonnet, Opus reviews `learn.py` | M | now |
| R | Report a problem | #9 (bundle half) | Sonnet, Opus reviews redaction | S | now |
| H | Doctor screen | #10 | Sonnet | S to M | now |

Why L is on Opus: it is security code (signature checks, signal forwarding) in bash and Swift, and none of it can run in the Linux cloud container. It has to be right on paper and then proven on the owner's Mac runner.

---

## 1. Facts the plan depends on (main at 648ee42)

- **Release path.** `.github/workflows/mac-beta.yml` runs on every push to main on the self-hosted Mac (`[self-hosted, macOS, ARM64]`): `mac/release/build.sh` then `publish_release.py`. No test step. `tests.yml` runs on `ubuntu-latest` and is blocked by Actions billing.
- **build.sh** packages the source (`package_source.py`: top-level non-test `.py`, `webapp/`, a few data files), writes `handsoff-source.sha256` next to it, downloads uv for both arches, compiles `HandsOffApp.swift` twice and lipos, ad-hoc signs, makes the DMG.
- **publish_release.py** replaces three assets on the `beta` release of the public `handsoff-releases` repo: DMG, source zip, sha256.
- **bootstrap.sh** (132 lines): curl to 8765 answers = open browser and exit; download sha256; if it equals `current`, reuse; else download zip and compare hashes; fall back to the installed version, then to the zip bundled in the app. Unzips into `versions/<sha>/`. Env is `envs/$ARCH-<source sha>` (so every merge = new venv). Falls back to `OLD` only if pip or `playwright install` fails. Writes `current`, deletes versions/envs other than current and OLD, then `exec "$PY" web.py`.
- **HandsOffApp.swift** (116 lines): `Bootstrap` runs `bash bootstrap.sh`, keeps 250 log lines in memory, `stop()` = `process.terminate()`, called from `.onDisappear`. No app delegate, so Cmd+Q may never call it.
- **web.py** has no signal handling. `Run` starts children with `Popen(...)` (no new session); `Run.stop()` = `proc.terminate()` on apply.py only, so Chromium can outlive it. `Handler.server_version = "HandsOff"`. `main()` stops runs only in the `finally` after `serve_forever`.
- **apply.py** claims the person with `paths.ACTIVE.lock()`, which removes `.run.lock` in an `atexit` hook. A default SIGTERM skips atexit, so the lock file stays (it is ignored later because the pid is dead, but the browser profile may still be held by an orphaned Chromium).
- **generic.py** `pause(page, msg)` = `dump_fields(page)` (writes `debug_fields.json`, passwords already hidden) + `ask_human(msg)` (imported from workday.py). Fillers: `fill_text`, `fill_years`, `fill_selects`, `fill_react_selects`, `fill_textareas`, `fill_radios` (workday), `fill_choice_buttons`, `fill_checkbox_groups`, `fill_checkboxes`, dates, experience, essays, richtext. `fill_all` ends with `clear_markers`.
- **Web app hooks** (`HO` in index.html): slots `apps-above-table, apps-actions, help, overview-actions, overview-side, row-badges, row-lead, row-menu, settings, side-card`; events `person, render, run-end, run-event, settings-open, settings-save, side, tracker`; `HO.screen()` adds a sidebar screen. There is **no slot on the Live run pause card**; chunk F adds two (see Contracts).
- **Byte-for-byte tests.** `test_approval.UnchangedWhenOffTests` and `test_discovery` compare old and new code on the same tracker: apply.py output, tracker bytes, `/api/tracker` and `/api/status` replies. Do not add prints to a normal apply run, keys to `/api/tracker`, or tracker columns.
- **Off limits for every chunk:** `workday.py` (Jeremy). Where a feature would need it, stop at the generic.py side and write in the PR what Workday would need.

---

## 2. File ownership

A chunk may create or edit freely the files in its row. Anything else is read-only for it.

| Owner | Files |
|---|---|
| CI | `.github/workflows/mac-beta.yml`, `.github/workflows/tests.yml`, new `tests/fast.txt`, `test_updater.py` (hermetic fix only), `docs/mac-beta-distribution.md` (runner and CI sections) |
| Q | `web.py` (signal handling in `main()`, `Run.__init__` Popen flags, `Run.stop()`, a new `ping_info()` and the `/api/ping` route), `apply.py` (SIGTERM handler and its note), new `test_clean_quit.py` |
| L | `mac/release/*` (bootstrap.sh, build.sh, publish_release.py, package_source.py, HandsOffApp.swift, Info.plist), new `mac/release/verify_source.swift`, `mac/release/sign_source.py`, `mac/release/make_signing_key.py`, new `release_keys/handsoff-ed25519.pub`, `requirements.txt`, new `test_release.py`, `docs/mac-beta-distribution.md` (signing and launcher sections) |
| F | `generic.py` filler call sites and the end of `fill_all` (NOT `pause` / `dump_fields`), new `filled.py`, `webapp/app/filled.js/.css`, new `test_filled.py`, `webapp/index.html` (the two run slots only, see Contracts) |
| N | `generic.py` `pause()` and `dump_fields()` only, new `learn.py`, `webapp/app/learn.js/.css`, new `test_learn.py` |
| R | new `support.py`, `webapp/app/report.js/.css`, new `test_support.py` |
| H | new `doctor.py`, `webapp/app/doctor.js/.css`, new `test_doctor.py` |
| Shared, append only | `webext.py` ROUTES (one commented block per chunk), the `<script>` / `<link>` lists in `webapp/index.html`, `.gitignore`, the CLAUDE.md file table (one row per new module). On a rebase conflict here, keep both sides. |
| Codex (see its handoff) | `paths.py`, `logos.py`, `ats_backfill.py`, `email_integration.py`, `webapp/app/email.js`, `find_jobs.py`, `updater.py`, README.md, START_HERE.md, the Set secret handler in `index.html` `bindProfile`, existing `webapp/app/*.css` (accessibility pass), new `migrate.py`, `webapp/app/migrate.js`, `runsummary.js`, `followup.js` |

F and N both edit generic.py, in different functions. Rebase on main before pushing; if both changed the same lines, stop and ask.

---

## 3. Contracts between chunks

Each side codes to these, and each side works when the other has not merged yet.

1. **`GET /api/ping`** (Q adds it; L, H use it). No token, Host check still on. Reply:
   `{"app": "HandsOff", "version": "<HANDSOFF_VERSION env, else git short sha, else 'dev'>", "release": <bool HANDSOFF_RELEASE_MODE>, "data": "<DATA_ROOT>", "busy": <number of live runs>, "pid": <web.py pid>}`.
   `web.ping_info()` returns the same dict, for doctor.py. Until Q merges, L's health check falls back to `curl -sI /` and a `Server: HandsOff` header.
2. **Version and update result** (L writes; H reads). bootstrap exports `HANDSOFF_VERSION=<source sha>` and writes `$SUPPORT/last-update.json`: `{"at": iso, "version": sha, "previous": sha|null, "state": "updated|same|kept_installed|bundled|rolled_back|failed", "message": "..."}`. In release mode `$SUPPORT` = `DATA_ROOT.parent`.
3. **Logs** (L writes; R, H read). bootstrap exports `HANDSOFF_LOG_DIR=$SUPPORT/logs` and tees its own and web.py's output to `$HANDSOFF_LOG_DIR/launcher.log`, rotated at 5 MB, keeping `launcher.log.1` and `.2`. Readers use `HANDSOFF_LOG_DIR`, else skip.
4. **Signed builds** (L writes build.sh; CI wires the secret). build.sh signs the zip when `HANDSOFF_SIGNING_KEY` is set (base64 of the 32-byte Ed25519 seed). It fails when `HANDSOFF_REQUIRE_SIGNING=1` and the key is missing. mac-beta.yml passes both env vars to the build step on publishing runs, and adds `handsoff-source.zip.sig` to what gets published (publish_release.py's ASSETS, owned by L).
5. **Build-only runs** (CI adds; L uses to prove Swift compiles). `workflow_dispatch` input `publish` (default false on non-main refs). Any branch can run the test + build jobs; only main with `publish: true` (or a push to main) publishes.
6. **Run slots** (F adds to index.html; N and later features use). In `vRun()`: `${HO.fill("run-pause",{pause:R.pause,person:S.person})}` right after the needs-you card's buttons row, and `${HO.fill("run-done",{run:R,person:S.person})}` right after the finished card. Two lines, nothing else in index.html. If N merges first, N adds them in exactly that form, and F keeps one copy.
7. **`filled_fields.json`** (F writes; N, R read). In the person's folder (`paths.ACTIVE.dir`). `{"url": ..., "at": iso, "job": "<tracker url or ''>", "fields": [{"label", "value", "kind": "text|select|radio|checkbox|react|date|textarea|file|button", "source", "confidence": "high|medium|low"}]}`. Reset when a new job starts. Password, passcode and PIN boxes: value `"(hidden)"`, same rule as `dump_fields`.
8. **`learn_pending.json`** (N writes and reads; nobody else).
9. **`email_integration.token_age(web, name)`** (Codex adds; H reads). Returns `{"connected": bool, "age_days": int|None, "expires_in_days": int|None}`. Until it exists, H shows "unknown".

---

## 4. Shared rules for every chunk (paste-in context)

- Repo `knietoagomez-blip/autoapply`, app name **HandsOff** in every user-facing string. Keep `autoapply`, module names, `AUTOAPPLY_*` env vars and `aa_` localStorage keys.
- Read CLAUDE.md first. Hard rules: never submit applications, never use `--auto-submit`, never commit secrets or `profiles/` (run `git status` before every commit), CAPTCHAs are for humans, never type passwords for the user.
- The owner's style: short, direct, no filler, **no em dashes** in UI text, docs or PR text. Say "the user" or "each profile", never "her".
- Never edit `workday.py`. Never edit a file another chunk or Codex owns (section 2). If you need a hook that isn't there, say so in the PR instead of editing around it.
- User data goes under `paths.DATA_ROOT` (web.py: `DATA_ROOT`), never `ROOT`. In release mode ROOT is `versions/<sha>/` and is replaced on update.
- Offline first: no CDN scripts, no external images. New web code goes in `webapp/app/<name>.js` (+ `.css`) using `HO` slots, events and `HO.screen()`; new API routes go in `webext.py` ROUTES with a handler `fn(web, name, args)` in your module. Never `import paths` from code that web.py loads at import time (web.py already imports it; new webext modules take paths from the `web` object: `web.folder(name)`, `web.DATA_ROOT`).
- Keep the byte-for-byte tests green (section 1). Add a test with each change. GitHub Actions may still be blocked by billing: run tests in the container (memory note `autoapply-local-test-runs`), only what changed while iterating, then the full suite once before opening the PR. Known baseline failure: `test_web_bulk ... test_export_this_view_and_everything`.
- After editing a big file, check no `def` went missing (`git diff main -- FILE | grep '^-def'`).
- One branch, one PR. PR body starts with the repo's attribution lines; assign and request review from `knietoagomez-blip`. End by updating the chunk's row in the CLAUDE.md file table.

---

## 5. Chunks

### CI: Test gate before every beta release (#1)

**Goal:** a push to main runs the test suite on the self-hosted Mac, and a failing test stops the beta publish. PR CI works again without billed minutes.

Steps:
1. `mac-beta.yml`: add job `test` on `[self-hosted, macOS, ARM64]`: checkout (fetch-depth 0, the byte-compare tests need old commits), create a throwaway venv with the runner's `uv` or `python3 -m venv` under `$RUNNER_TEMP`, `pip install -r requirements.txt`, `python -m playwright install chromium` with `PLAYWRIGHT_BROWSERS_PATH=$HOME/Library/Caches/handsoff-ci-browsers` (reused between runs), then `python -m unittest discover -p "test_*.py"`. Env: `HANDSOFF_NO_UPDATE=1`, `CI=1`. `build-and-publish` gets `needs: test`.
2. Contract 4: pass `HANDSOFF_SIGNING_KEY: ${{ secrets.HANDSOFF_SIGNING_KEY }}` and `HANDSOFF_REQUIRE_SIGNING: "1"` to the build step only when publishing.
3. Contract 5: `workflow_dispatch` input `publish` (boolean, default false). Remove the job-level `if: github.ref == 'refs/heads/main'` from build; put the publish step under `if: github.ref == 'refs/heads/main' && (github.event_name == 'push' || inputs.publish)`. Upload the DMG as a workflow artifact on build-only runs so a branch build can be tried.
4. `tests.yml`: run on the self-hosted Mac for `push` to main, `workflow_dispatch`, and `pull_request` only when `github.event.pull_request.head.repo.full_name == github.repository` (no forks). `concurrency: group: tests-${{ github.ref }}, cancel-in-progress: true`. Same venv steps as above. Keep an `ubuntu-latest` fast-tier job (`tests/fast.txt`) that is allowed to fail to queue (billing) and isn't required.
5. `tests/fast.txt`: the test modules that need no browser and finish in under 3 minutes (measure). Run with `python -m unittest $(cat tests/fast.txt)`.
6. Make `test_updater.WebBanner.test_api_and_busy_refusal` hermetic (handoff `codex-ci-failure-handoff-2026-11-27.md` has the exact fix: mock `web.m.updater.update`). Check for any other test that runs git against the real checkout or writes outside a temp dir; fix those in tests only.
7. `docs/mac-beta-distribution.md` runner section: run the runner as a separate macOS user with no HandsOff profiles; release token scoped to `handsoff-releases` only; no `pull_request` from forks; the signing key secret; where browsers are cached; how to start a build-only run from a branch. List what only the owner can do, with exact clicks: add `HANDSOFF_SIGNING_KEY` (after chunk L's key script), check the runner is online, turn on branch protection for main (require PR, no force push).

Done when: on a branch, a manual run of mac-beta.yml runs tests and builds without publishing; a deliberately failing test (in a throwaway commit, not merged) stops the build job; the YAML passes `actionlint` if available.

**Prompt:**
> You are the executor for chunk CI of the HandsOff Top 10 plan. Read `/mnt/project-files/plans/top10-claude-threads.md` sections 1 to 4 and "CI" (the same file is `docs/plans/top10-plan.md` once its PR merges), then CLAUDE.md. Repo knietoagomez-blip/autoapply, branch off latest main. You own only `.github/workflows/mac-beta.yml`, `.github/workflows/tests.yml`, new `tests/fast.txt`, `test_updater.py` (hermetic fix) and the runner/CI sections of `docs/mac-beta-distribution.md`. Do the 7 steps in the CI section, keeping contracts 4 and 5 exact (chunk L codes against them). Never let the self-hosted runner run fork PRs. Do not edit mac/release/* (chunk L) or workday.py. You can't run the Mac runner from the cloud: validate YAML syntax locally, run `test_updater.py` and the fast tier in the container, and say in the PR exactly what the owner must click to try a build-only run. Open one PR with the repo's attribution lines, short and direct, no em dashes.

---

### Q: Clean quit and /api/ping, server side (#6 Python half)

**Goal:** when HandsOff is told to quit (SIGTERM, SIGHUP, Ctrl+C), every run stops, Chromium closes, `.run.lock` is freed, and nothing is left running. A tiny ping tells the launcher it is really HandsOff and whether a run is live.

Steps:
1. `web.py` `Run.__init__`: start children in their own process group: `start_new_session=True` on POSIX, `creationflags=subprocess.CREATE_NEW_PROCESS_GROUP` on Windows.
2. `Run.stop(grace=10)`: send SIGTERM to the group (`os.killpg(os.getpgid(pid), SIGTERM)`; Windows: `proc.send_signal(CTRL_BREAK_EVENT)` then `terminate()`), wait up to `grace` seconds, then SIGKILL the group. Keep the "Stopped from the web page." line for the page's Stop button. Make it safe to call twice.
3. `web.py` `main()`: install handlers for SIGTERM and SIGHUP (POSIX) that set a flag and call `srv.shutdown()` **from a new thread** (calling it on the serving thread deadlocks). The existing `finally` then stops every run (in parallel threads, so 3 runs don't take 30 s) and exits 0. Ctrl+C keeps working.
4. `apply.py`: a SIGTERM handler that raises `SystemExit(143)` (so `finally` blocks and the atexit lock release run). Make sure the Playwright context is closed in a `finally` around the main loop (it may already be; check). The job being worked on keeps its status; add the note "stopped when HandsOff closed <date>" the same way other notes are added. No other output change in a normal run (byte tests).
5. `ping_info()` and `GET /api/ping` (contract 1), served before the token check, after the Host check.
6. `test_clean_quit.py`: start the web app in a sandbox (reuse `test_approval.Sandbox` / `Web`), start a fake run whose script spawns a grandchild `sleep 300` and holds a fake `.run.lock` via `paths.Person.lock()`, send SIGTERM to web.py, assert: web.py exits within 15 s, the grandchild is gone, the lock file is gone. Second test: `/api/ping` shape, no token needed, wrong Host refused. Third: page Stop button still works and still kills the grandchild.

Done when: the three tests pass, the byte tests pass, and `python web.py` then Ctrl+C during a fake run leaves no child process.

**Prompt:**
> You are the executor for chunk Q of the HandsOff Top 10 plan. Read `/mnt/project-files/plans/top10-claude-threads.md` sections 1 to 4 and "Q", then CLAUDE.md. Branch off latest main. You own only the parts of `web.py` and `apply.py` listed in section 2 for Q, plus new `test_clean_quit.py`. Do steps 1 to 6. `/api/ping` must match contract 1 exactly; the launcher chunk L depends on it. Do not edit paths.py (Codex owns it; the lock is already released by atexit once apply.py exits through SystemExit), workday.py, or anything in mac/. Keep `test_approval.UnchangedWhenOffTests` and `test_discovery` green: no new output in a normal run, no new keys in /api/tracker. Run test_clean_quit.py, test_approval.py, test_web_ui.py and test_updater.py, then the full suite once. One PR with the repo's attribution lines.

---

### L: Launcher safety (#2, #3, #5, #6 Swift half, #9 launcher log). Opus.

**Goal:** testers only ever run code that was tested (CI), signed by the owner's key, and actually starts. A bad release rolls back by itself, and Quit is clean.

Order inside the chunk (one PR, or a stack of two: 5+3 then 2+6): #5, #3, log, #2, #6.

**#5 Pinned packages, env keyed by requirements.txt**
- Pin exact versions in `requirements.txt` (`==`), using what the tests pass with today. Comment the playwright line: changing it downloads a new Chromium (about 150 MB).
- bootstrap: `REQ_HASH=$(shasum -a 256 "$VERSION/requirements.txt" | cut -c1-16)`, env = `envs/$ARCH-$REQ_HASH`. Write the env name into `versions/<sha>/.env-name` so rollback knows which env goes with which version. Cleanup keeps the envs named by `current` and `previous`.
- Run `playwright install chromium` only when the env is new or its playwright version changed (marker file in the env).

**#3 Health check and real rollback**
- Keep `$SUPPORT/current` and a new `$SUPPORT/previous`. Never write `current` before the new version has answered.
- Start web.py in the background (`"$PY" web.py & WEB=$!`), poll `/api/ping` (contract 1; fall back to `Server: HandsOff` on `/`) every 0.5 s for up to 90 s. Answered: write `current` (old current becomes `previous`), write `last-update.json` (contract 2), then `wait $WEB`. Not answered or exited early: kill it, start `previous` the same way, state `rolled_back`, and print one plain line saying so.
- Second-launch check: only treat 8765 as HandsOff if `/api/ping` says `"app": "HandsOff"` (or the Server header does). Something else on the port: print "Port 8765 is used by another app. Quit it and open HandsOff again." and exit 1.
- "Use previous version" button in the Swift window (shown when `previous` exists and nothing is running): writes `$SUPPORT/use-previous`, restarts bootstrap. bootstrap honors the flag once (swap current and previous, skip download), then deletes it.
- Export `HANDSOFF_VERSION`.

**Launcher log (#9, launcher half)**
- At the top of bootstrap: `mkdir -p "$SUPPORT/logs"`, rotate `launcher.log` at 5 MB (keep .1 and .2), then `exec > >(/usr/bin/tee -a "$SUPPORT/logs/launcher.log") 2>&1`. Export `HANDSOFF_LOG_DIR` (contract 3). Prefix each bootstrap line with a time.

**#2 Signed source archive**
- Decision (made in this plan): **Ed25519 with Apple CryptoKit** for verifying, so nothing third-party ships in the app and no Python is needed before the env exists. `verify_source.swift` is a ~40-line CLI: `verify-source <pubkey-b64> <file> <sig-b64-file>`, exit 0 only on a valid signature (`Curve25519.Signing.PublicKey(rawRepresentation:).isValidSignature`). build.sh compiles it for both arches into `Resources/verify-source`.
- Signing: `sign_source.py` (runs on the runner with `cryptography` in a throwaway uv env that build.sh creates) reads `HANDSOFF_SIGNING_KEY`, writes `handsoff-source.zip.sig` (base64 signature of the zip bytes). Contract 4 for when the key is missing. build.sh then runs the freshly built `verify-source` on the signed zip and fails the build if it doesn't verify: that is the Mac-side test of the Swift code.
- `make_signing_key.py`: run once by the owner on his Mac. Prints the private seed (base64) once for him to paste into the `HANDSOFF_SIGNING_KEY` repo secret, writes the public key to `release_keys/handsoff-ed25519.pub`. Never writes the private key to disk inside the repo. build.sh copies the public key to `Resources/release.pub`.
- `publish_release.py`: add `handsoff-source.zip.sig` to ASSETS. Upload order: sig first, then zip, then sha256 (a tester opening mid-upload gets a mismatch and keeps the installed version, which is fine).
- bootstrap: a downloaded zip is installed only if the signature verifies **and** the SHA-256 matches. Missing or bad signature: keep the installed version; no installed version: use the bundled zip (trusted because it shipped inside the app). Print a plain reason. Never install unverified source.
- Document key rotation in `docs/mac-beta-distribution.md`: a new key needs a new DMG; old DMGs keep refusing new-key archives and stay on their installed version until the tester downloads again.

**#6 Swift half**
- Add an `NSApplicationDelegate` (`@NSApplicationDelegateAdaptor`): `applicationShouldTerminateAfterLastWindowClosed` = true; `applicationShouldTerminate` asks `/api/ping` (1 s timeout); if `busy > 0`, an NSAlert "A run is in progress. Quit anyway?" (Quit / Keep running). On quit: `process.terminate()` (SIGTERM to bash), wait up to 12 s for the process to end (`.terminateLater`, then `reply(toApplicationShouldTerminate:)`), then SIGKILL.
- bootstrap: `trap 'kill -TERM $WEB 2>/dev/null; wait $WEB' TERM INT HUP` so the signal reaches web.py (chunk Q makes web.py stop runs and Chromium on SIGTERM).
- `caffeinate -i -w $WEB &` once web.py has answered, so the Mac doesn't sleep at a pause while HandsOff is open. (A run-only caffeinate is a later refinement.)
- Remove `.onDisappear { stop() }` (the delegate handles it).

**Tests (Linux container):** `test_release.py`: sign a temp file with `sign_source.py` and verify with `cryptography`; tampered file and missing sig fail; `package_source.py` output unchanged except intended. For bootstrap, make the binaries overridable for tests (`CURL=${HANDSOFF_TEST_CURL:-/usr/bin/curl}` and the same for `shasum`, `unzip`, `ditto`, `open`, `uv`, `verify-source`) and run bootstrap with fakes in a temp SUPPORT dir: (a) good update becomes current, (b) bad signature keeps the installed version, (c) a web.py that exits at once rolls back to previous, (d) same requirements hash reuses the env, (e) `use-previous` flag swaps once, (f) a non-HandsOff server on the port gives the plain message. `test_mac_app.py` must keep passing.

**On the Mac (The owner or the runner):** a build-only run of mac-beta.yml (contract 5) proves the Swift compiles and that `verify-source` accepts the signed zip.

Done when: the bootstrap tests pass in the container, a build-only run passes on the runner, and on the owner's Mac: a tampered zip is refused, a web.py that crashes on import rolls back, Cmd+Q during a run leaves no Chromium (`pgrep -f "Chromium|chrome-headless"` empty).

**Prompt:**
> You are chunk L of the HandsOff Top 10 plan, and you write this one yourself on Opus (security code that can't run in the cloud). Read `/mnt/project-files/plans/top10-claude-threads.md` sections 1 to 4 and "L", then CLAUDE.md and `docs/mac-beta-distribution.md`. Branch off latest main. You own `mac/release/*`, the new signing files, `release_keys/`, `requirements.txt`, `test_release.py` and the signing/launcher sections of the distribution doc. Do #5, #3, the launcher log, #2, then the Swift half of #6, exactly to contracts 1 to 5 (chunk Q builds /api/ping, chunk CI wires the signing secret and build-only runs). The signature design is decided: Ed25519, verified by a small CryptoKit CLI bundled in the app, signed by `sign_source.py` on the runner; never install source that fails the signature or the SHA-256. Do not edit web.py, apply.py, the workflows or workday.py. Make bootstrap's binaries overridable so its fallbacks are tested in the container with fakes. In the PR, list exactly what the owner must do (run `make_signing_key.py`, add the secret, start a build-only run, re-download the DMG). One PR (or a two-PR stack) with the repo's attribution lines.

---

### F: "What I filled" sheet at the review pause (#7)

**Goal:** at every pause, especially the review page, the user sees each field the app filled on this page, its value, and why (which profile key or rule), with weak matches flagged. The last chance to catch a wrong answer.

Steps:
1. `filled.py` (no Playwright import, no paths import at module level): `start(job_url)`, `record(label, value, kind, source, confidence)`, `save(folder)`, `which_rule(label, rules)`. Sources: `profile:<key>`, `text_answers:<n>`, `answers:<n>`, `builtin:<n>` (index into `rules_for` output), `essay:<name>`, `experience:<n>`, `date:<key>`, `fallback:<what>`, `default`, `upload:<kind>`. Confidence: high = profile key or a profile-written rule; medium = built-in rule, essay keywords, fallback; low = `default`, a guess, a closest-option pick that wasn't an exact text match.
2. `which_rule` must give the same first match as `workday.answer_for` (read it; don't edit it). Add a test that runs both over 30 sample labels from the mocks and compares.
3. In generic.py, one line per filler where a value is actually set: `filled.record(...)`. Fillers: `fill_text`, `fill_years`, `fill_selects`, `fill_react_selects` (+ isMulti), `fill_tag_inputs`, `fill_textareas`, richtext, radios (the generic call site, not workday.fill_radios itself: record from its return or by reading the checked radio after), `fill_choice_buttons`, `fill_checkbox_groups`, `fill_checkboxes`, dates.py and experience.py calls, uploads (file name only). `filled.start()` where `apply_generic` begins a job; `filled.save(paths.ACTIVE.dir)` at the end of `fill_all` (before `clear_markers`). Do not touch `pause()` or `dump_fields()` (chunk N).
4. Route `GET /api/filled` (webext, `filled.handle_get`): reads `web.folder(name) / "filled_fields.json"`, `{}` if missing.
5. `webapp/index.html`: add the two run slots (contract 6). Nothing else.
6. `webapp/app/filled.js/.css`: in `run-pause`, a collapsible "What I filled (N)" panel, open by default when the pause kind is `review`. Table: field, value (cut to 80 chars, full on hover), source in plain words ("Your profile: gpa", "Your answer rule 3", "Built-in rule", "Guess"), confidence chip (green / amber / red, plus the word, so it's not color only). Red rows first. A count badge "2 to check" in the panel header. Reloads on each `pause` event. Under 900px: stacked cards. Uses `visual.css` tokens; works in both themes.
7. `.gitignore`: `filled_fields.json`.
8. `test_filled.py`: run `fill_all` on the Greenhouse and Phenom mocks with a sample profile, assert every filled box appears with the right source; a closest-option pick is `low`; a password box is `(hidden)`; web test that the panel shows on a fake review pause and lists the red rows first.

Workday: out of scope. In the PR, write what `workday.run_steps` would need to call (`filled.start/record/save`) for Jeremy.

Done when: on the two mocks the review pause lists every filled field with its source, the byte tests pass, and no Workday file changed.

**Prompt:**
> You are the executor for chunk F of the HandsOff Top 10 plan. Read `/mnt/project-files/plans/top10-claude-threads.md` sections 1 to 4 and "F", then CLAUDE.md (generic.py section). Branch off latest main. You own new `filled.py`, `webapp/app/filled.js/.css`, `test_filled.py`, the filler call sites and the end of `fill_all` in generic.py, and exactly two slot lines in `webapp/index.html` (contract 6). Chunk N edits generic.py's `pause()` and `dump_fields()` in parallel: don't touch those, rebase before pushing. Never edit workday.py; `which_rule` must mirror `workday.answer_for` without changing it. Keep `test_approval.UnchangedWhenOffTests` green (no new prints, no tracker changes) and every existing generic mock test green. Write `filled_fields.json` exactly per contract 7. One PR with the repo's attribution lines.

---

### N: Learn this answer (#8). Sonnet, Opus reviews learn.py.

**Goal:** when the user answers a paused question by hand, HandsOff offers to save it as a rule, so the same question doesn't pause next time. Every pause becomes one less pause.

Steps:
1. generic.py: split `dump_fields(page)` into `snapshot(page) -> dict` (the current JS, unchanged output) and the write. `pause(page, msg)`: `before = snapshot(page)`, write debug_fields.json as today, `ask_human(msg)`, then (only if it returns normally, so `SubmittedByHand` still propagates untouched) `after = snapshot(page)` and `learn.note_changes(paths.ACTIVE.dir, before, after, page_url)`. Wrap the learn call in `try/except Exception` so learning can never break a run. No new output in a normal run.
2. `learn.py` `note_changes`: match fields by (name or id, else label). A suggestion is a field whose value went from empty to filled or changed, on the same URL path. Skip: password/secret boxes (`(hidden)`), file inputs, hidden fields, labels that `generic.TEXT_FIELDS` maps to a profile key (name, email, phone, address, school...), values over 300 characters (store as `kind: "essay"`, offered as "save as an essay" with the label as keywords), and labels already matched by a profile rule (the user overrode a rule: store as `kind: "override"`, shown with the old answer). Append to `learn_pending.json` (contract 8), deduped by normalized label, max 200 items.
3. `learn.py` `rule_for(suggestion)`: a regex from the label: lower case, drop stop words and punctuation, keep the 2 to 5 most distinctive words joined with `.{0,40}` in label order, escaped. Must match the original label and must not match any label in the mocks' other questions (test this over all mock labels). select/radio/checkbox -> an `answers:` entry `{match, answer}` (answer = the option text chosen). text -> `text_answers:` entry.
4. `learn.py` `save(web, name, items)`: insert the entries **as text** at the end of the existing `answers:` / `text_answers:` block in profile.yaml (find the top-level key line, the block ends at the next line with zero indent that isn't a comment), so comments and order survive; create the block at the end of the file if missing. Then call `web.save_profile(name, raw)` (already validates YAML and regex, and backs up to profile.yaml.bak). Refuse during a run (`web.check_idle`). Remove saved or ignored items from the pending file.
5. Routes (webext): `GET /api/learn`, `POST /api/learn/save` (`{items: [{id, match, answer}]}`, the user may have edited `match`), `POST /api/learn/ignore`. `POST /api/learn/test` runs the existing rule tester on a candidate regex against the labels seen so far.
6. `webapp/app/learn.js/.css`: in `run-done` (contract 6) and `overview-side`: "Save N answers for next time?" card. Each item: the question, the answer, the rule (editable), a live "matches / doesn't match" check against the question, Save and Ignore, and Save all. In `run-pause`: one small line "You changed 2 answers on this page. You can save them when the run ends." Plain words, both themes, phone width.
7. `.gitignore`: `learn_pending.json`.
8. `test_learn.py`: mock page; fill; change a select and a text box "by hand" between the two snapshots (call `note_changes` with before/after, and one end-to-end test with a stub `ask_human` that edits the page); suggestions appear; password and name boxes never do; save writes rules into a profile.yaml that has comments and the comments survive; a second fill of the mock now fills those fields; a SubmittedByHand during the pause still propagates.

Done when: those tests pass, `test_manual_submit.py` and the byte tests pass, and saving never happens during a run.

**Prompt:**
> You are the executor for chunk N of the HandsOff Top 10 plan. Read `/mnt/project-files/plans/top10-claude-threads.md` sections 1 to 4 and "N", then CLAUDE.md (profile.yaml, generic.py and manual_submit sections). Branch off latest main. You own only generic.py's `pause()` and `dump_fields()`, new `learn.py`, `webapp/app/learn.js/.css` and `test_learn.py`. Chunk F edits other generic.py functions in parallel and adds the `run-pause` / `run-done` slots (contract 6); if they aren't on main yet, add them in exactly that form. A learned rule that matches the wrong question can make the app submit a wrong answer, so be conservative: the regex must match its own question and none of the other mock questions, every save is the user's explicit click, and saves go through `web.save_profile` (validation + backup). Never edit workday.py. `SubmittedByHand` must still propagate untouched. When learn.py is done, stop and ask the Opus architect thread to review `rule_for` and `save` before opening the PR. One PR with the repo's attribution lines.

---

### R: Report a problem (#9 bundle half). Sonnet, Opus reviews redaction.

**Goal:** one click makes a zip a developer can debug from, with the user's personal values removed. Nothing is uploaded anywhere.

Steps:
1. `support.py` `build_report(web, name) -> {"path", "files": [...], "size"}`. Zip in `web.DATA_ROOT / "reports" / handsoff-report-<date>-<time>.zip` (keep the newest 5). Contents: `run.log` (last 2,000 lines), `debug_fields.json`, `filled_fields.json` if present, launcher logs from `HANDSOFF_LOG_DIR` if set (contract 3, last 2,000 lines each), `about.json` (`web.ping_info()` if it exists else app name and git sha, OS, Python, Playwright version, release mode), `profile-keys.json` (key names only, and whether each is blank), `tracker-counts.json` (status counts only, no rows).
2. Never include: secrets.env, accounts.json, browser-profile, any PDF or upload, profile.yaml itself, tracker.csv, status_history.json, email files, learn_pending.json.
3. Redaction (`redact(text, values)`): collect every scalar value from profile.yaml (recursively, including answers / text_answers / essays / experience), every value from the person's and the shared secrets.env, the profile folder name, and the user's home path. Replace each (case-insensitive, longest first, values under 3 characters skipped, plus each word of a multi-word name over 3 characters) with `[redacted:<key>]`. Then regexes for emails, phone numbers, street addresses (number + street word), US zip codes next to a state, and URL query strings (`?...` replaced with `?[redacted]`). Apply to every text file before it enters the zip.
4. Routes: `POST /api/report` (refused while a run is going for that person? No: allowed, it only reads), `GET /api/report/download?file=` (only names in the reports folder, `Content-Disposition: attachment`), `POST /api/report/reveal` (Mac: `open -R <path>`; elsewhere returns the path).
5. `webapp/app/report.js/.css`: a "Report a problem" item in the `help` slot and the `settings` slot. Dialog: what will be included (the file list), "Make report", then Download, Show in Finder (Mac), and a mailto: link with a short template ("What happened, which job, what you expected"). Says plainly: "Nothing is sent. You choose who gets this file."
6. `test_support.py`: plant a profile with a name, email, phone, address, school, GPA, an answer, an essay, and secrets; plant run.log / debug_fields.json containing all of them; build; open the zip; assert none of the planted values (any case) appear, the forbidden files are absent, and the counts file has no URLs. Web test for the three routes and path-traversal refusal on download.

Done when: the redaction test passes with every planted value gone, and the dialog works in both themes.

**Prompt:**
> You are the executor for chunk R of the HandsOff Top 10 plan. Read `/mnt/project-files/plans/top10-claude-threads.md` sections 1 to 4 and "R", then CLAUDE.md. Branch off latest main. You own only new `support.py`, `webapp/app/report.js/.css` and `test_support.py`, plus append-only lines in webext.py ROUTES and the index.html script/link lists. Read launcher logs only through `HANDSOFF_LOG_DIR` (contract 3) and version info through `web.ping_info()` if it exists; both may be missing. Redaction is the point of this feature: write the planted-values test first, make it thorough, and when it passes stop and ask the Opus architect thread to review `redact()` before opening the PR. Nothing is ever uploaded. One PR with the repo's attribution lines.

---

### H: Doctor screen (#10)

**Goal:** one page of green, amber and red checks, each with a fix, so setup problems are found before a run fails.

Steps:
1. `doctor.py` `run_checks(web, name, online=False) -> [{"id", "group", "status": "ok|warn|fail|unknown", "title", "detail", "fix", "link"}]`. Never returns a secret value; use `web.read_secret_names()`.
   - App: version and release mode (`web.ping_info()` if present), last update (`last-update.json`, contract 2, if present), Python version, Playwright installed and its Chromium present.
   - Keys: APIFY token set; with `online=True`, one GET to `https://api.apify.com/v2/users/me` with an `Authorization: Bearer` header, 5 s timeout, cached 1 hour. FIRECRAWL_API_KEY set only if the firms list uses `careers_page`.
   - Profile: profile.yaml parses; basics filled (first and last name, email, phone, school, grad year); resume, transcript, cover letter files exist, are PDFs (magic bytes), size warn over 5 MB, fail over 10 MB; WORKDAY_PASSWORD set if any tracker row's link is Workday (use `ats.py` if the column exists, else the host); email codes: EMAIL_APP_PASSWORD or Gmail OAuth connected; Gmail token age via `email_integration.token_age` (contract 9), else "unknown".
   - Machine: free disk where DATA_ROOT lives (warn under 3 GB, fail under 1 GB); in release mode, the size of `browsers/` and `envs/`.
   - Old data: in release mode, `~/Desktop/autoapply/profiles` exists: warn "You have data in the old HandsOff folder", fix points to the import button when Codex's `/api/migrate` route exists, else to START_HERE.
2. Route `GET /api/doctor?online=0|1` (webext).
3. `webapp/app/doctor.js/.css`: `HO.screen()` "Health check" after Profile; runs once when opened; "Check keys online" button for the network checks; groups with a summary line ("2 things to fix"); each row has the fix text and a link to the right screen (Profile, Settings) where one exists. A red dot on the sidebar item when any check fails (from the last result, kept per person in memory, not localStorage).
4. `test_doctor.py`: unit tests per check with temp folders (missing resume, a non-PDF, a 12 MB file, missing Workday password with a Workday row, low disk via a patched `shutil.disk_usage`); assert no secret value appears in any output; the online check is skipped unless asked and is mocked in tests; web test for the route and screen.

Done when: on a fresh profile the screen lists exactly what's missing with a fix for each, and no output contains a secret value.

**Prompt:**
> You are the executor for chunk H of the HandsOff Top 10 plan. Read `/mnt/project-files/plans/top10-claude-threads.md` sections 1 to 4 and "H", then CLAUDE.md. Branch off latest main. You own only new `doctor.py`, `webapp/app/doctor.js/.css` and `test_doctor.py`, plus append-only lines in webext.py ROUTES and the index.html script/link lists. Read version, update result, logs and Gmail token age only through contracts 1, 2, 3 and 9, and show "unknown" when they're not there yet (other chunks and Codex are building them in parallel). Never return a secret value; network checks run only when the user presses "Check keys online". Don't edit email_integration.py, paths.py or web.py. One PR with the repo's attribution lines.

---

## 6. Order and merging

```
CI ─────────────► (merge first: turns the test gate on)
Q  ─────────────► (any time; L falls back until it lands)
L  ─────────────► (after CI, so its build-only run exists; needs the owner's key + secret before publishing)
F  ─┐
N  ─┴─ generic.py, different functions: rebase on whichever merges first
R  ─────────────►
H  ─────────────►
```

All seven can start now. Suggested merge order: CI, Q, L, F, N, R, H. After L merges, testers must download the new DMG once (the old app doesn't check signatures).

The owner's own steps, in order: (1) after L's PR is up, run `python3 mac/release/make_signing_key.py` on his Mac and add the `HANDSOFF_SIGNING_KEY` secret; (2) start a build-only run of "Build HandsOff Mac beta" on L's branch; (3) turn on branch protection for main; (4) after L merges, re-download the DMG and tell testers to.

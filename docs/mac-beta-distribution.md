# Mac beta distribution

## User install

The `mac/release` launcher is a small universal SwiftUI app. One disk image works on Apple silicon and Intel Macs. It contains a matching `uv` binary for each architecture, the `verify-source` signature checker and the release public key. On first open, the launcher downloads the current `beta` source archive from GitHub, checks its SHA-256 and its Ed25519 signature, installs Python 3.12 and the pinned requirements, installs Playwright Chromium, and starts the dashboard. These downloads require an internet connection; the browser download is the largest part and may take several minutes.

Mutable data is stored in `~/Library/Application Support/HandsOff/data`. Runtime environments, browser binaries, and versioned source live alongside it but in separate folders. The beta launcher does not use Git, and `updater.py` is disabled in release mode.

The first profile is created in the dashboard. Its details are edited in the Profile screen; PDF resume, transcript and cover letter uploads save directly into the private profile folder. Service keys are written to private `secrets.env` files with mode 0600. Do not put user data in a GitHub release or app bundle.

## Launcher (bootstrap.sh)

Files in `~/Library/Application Support/HandsOff`:

| File | Meaning |
|---|---|
| `current`, `previous` | Source SHA-256 of the running version and of the last good one before it. |
| `versions/<sha>/` | Unpacked source. `.env-name` says which env it runs in. Only current and previous are kept. |
| `envs/<arch>-<hash>` | Python env named by the first 16 hex of `requirements.txt`'s SHA-256, so versions with the same requirements share one env. A merge that doesn't touch `requirements.txt` installs nothing. |
| `skip-version` | A version that didn't start, or that the user went back from. The launcher won't install it again; a newer release is tried. |
| `use-previous` | Written by the app's "Use previous version" button. Honored once. |
| `last-update.json` | Result of the last launch: `{"at", "version", "previous", "state", "message"}`, state one of `updated`, `same`, `kept_installed`, `bundled`, `rolled_back`, `failed`. |
| `logs/launcher.log` | The launcher's lines (with a time) and web.py's output. Rotated at 5 MB, keeps `.1` and `.2`. Exported to web.py as `HANDSOFF_LOG_DIR`. |

Each launch:

1. If port 8765 answers as HandsOff (`/api/ping` says `"app": "HandsOff"`, or the `Server: HandsOff` header), it opens the page and exits. Anything else on the port: "Port 8765 is used by another app. Quit it and open HandsOff again."
2. Picks a version: the previous one if `use-previous` is set, else the release on GitHub if it is new, verified and not in `skip-version`, else the installed one, else the zip inside the app.
3. Prepares the env (`uv pip install` only for a new requirements hash; `playwright install chromium` only for a new env or a changed playwright line).
4. Starts `web.py --no-open` with `HANDSOFF_VERSION=<sha>` and waits up to 90 s for it to answer. Only then does it write `current` (old current becomes `previous`) and open the browser. If it exits or doesn't answer, it is stopped and the launcher starts current, then previous, the same way (`rolled_back`), and marks the failed one in `skip-version`.
5. Runs `caffeinate -i -w <web.py pid>` so the Mac doesn't sleep at a pause, and waits for web.py.

Quitting: the app's delegate asks `/api/ping` (1 s); if `busy > 0` it asks "A run is in progress. Quit anyway?". On quit it sends SIGTERM to bootstrap, which forwards it to web.py, waits up to 12 s, then SIGKILL. Closing the window quits the app.

`requirements.txt` uses exact versions. Changing any line builds a new env for every tester on their next launch; changing the playwright line also downloads a new Chromium (about 150 MB).

Every program the launcher calls can be swapped with a `HANDSOFF_TEST_*` variable; `test_release.py` runs the launcher with fakes on Linux. The app removes all `HANDSOFF_TEST_*` variables before it starts the launcher.

The Gmail Desktop OAuth client credential is bundled inside the Mac app because Google's token endpoint may require it. Google classifies Desktop clients as public: this credential can be extracted from the app and does not grant Gmail access on its own. Every person must still approve read-only access, and their OAuth tokens remain in their own Mac credential store. The source archive does not contain the credential. bootstrap.sh exports it to web.py as `HANDSOFF_GOOGLE_CLIENT_SECRET`.

## Launcher window (R4)

The window shows five steps (Download, Python, Packages, Browser, Start) with the raw log behind "Details". bootstrap.sh prints one machine line per event, with no timestamp, so the app can match `^@@`. The app never shows these lines in the log text, and ignores unknown keywords.

```
@@step <id> <state> [eta]   id: download python packages browser start (in this order)
                            state: start | done | skip | fail | a percent 0..100
                            eta: optional seconds left, like 90s (only when a real estimate exists)
@@ready <version12>         web.py answered: the window offers "Open dashboard" and the version
@@failed <reason>           bootstrap is about to exit non-zero: the window opens Details
```

Every successful path ends each of the five ids in done or skip and then prints `@@ready`. Cached versions, offline "keeping installed version", Use previous version and "already running" print skip for what they don't do. After a failed start the rollback prints a second sequence that begins with `@@step download skip`, and a restart after "Restart to update" begins a fresh one at `download`; the app resets its list when it sees `download start` or `download skip` after a fail or a ready. A failure path stops at the failing step (`fail`) and prints `@@failed`. Versions started by start.command or git do not print these lines.

## Merge-to-beta flow

`.github/workflows/mac-beta.yml` runs when `main` changes. One job, `test-build-publish`, runs the whole test suite first and then builds and publishes as later steps of the same job, so a failing test stops the beta from publishing. It is one job on purpose: the Mac runner takes one job at a time, and a separate build job would go back into the queue after the tests, where a PR test run could take the runner first. It uses a self-hosted Apple silicon Mac runner to build one universal app, package only runtime files from that exact commit, and publish assets to a rolling prerelease tagged `beta` in the separate public `handsoff-releases` repository. GitHub does not charge Actions minutes for self-hosted runner jobs; you provide the Mac and keep it online for merges to publish. The private source repository is not made public. The launcher downloads the latest source archive on each open, verifies the checksum, and installs it without replacing the app or touching profile data. Thus a merge to `main` becomes a source update on the next app launch. Anything inside the app bundle (the Swift launcher, bootstrap.sh, `HandsOff.icns`) changes only when the person installs a new disk image. The Dock icon is the exception: while the app runs it shows `webapp/app-icon.png` from the installed source, so a recolored icon reaches the Dock on the next launch; Finder and Launchpad keep the bundle icon until the new disk image is installed.

Before publishing, add the Google Desktop OAuth client secret to the private `autoapply` repository's Actions secrets as `HANDSOFF_GOOGLE_CLIENT_SECRET`; the workflow embeds it in the public Mac app bundle, not the source archive. Since this is a public Desktop client credential, treat it as non-confidential and never use a Web client secret here.

The public `knietoagomez-blip/handsoff-releases` repository and initial `beta` release now exist. The installed app checks that release for updated source each time it opens. Automatic publishing after future merges still needs setup: create a fine-grained token with Contents read/write on only the release repository and add it to the private `autoapply` repository under Settings > Secrets and variables > Actions as `HANDSOFF_PUBLIC_RELEASE_TOKEN`. Then add a repository-level self-hosted runner under Settings > Actions > Runners, choose macOS and Apple silicon, run GitHub's setup commands on your Mac, and install the runner as a service. The runner's registration token expires after one hour; create it only when you're ready to configure the runner.

No Apple certificate, paid Apple membership, or GitHub-hosted runner minutes are required for beta publishing. GitHub Releases are public downloads. The [tests workflow](../.github/workflows/tests.yml) runs the full suite for pull requests (not pushes to main, which the beta workflow already tests) on the same self-hosted Mac, so it needs no billed minutes. Its small `fast` job still uses a GitHub-hosted Ubuntu runner and may not start when billing is blocked, so it is never required. GitHub says self-hosted runners are free to use with Actions, while you provide the machine; see [self-hosted runner documentation](https://docs.github.com/en/actions/concepts/runners/self-hosted-runners) and [adding a runner](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/add-runners).

## Signed source updates

The source zip is signed with an Ed25519 key that only the build runner has (`HANDSOFF_SIGNING_KEY` repo secret, base64 of the 32-byte seed). The app ships the public key (`release_keys/handsoff-ed25519.pub`, copied to `Resources/release.pub`) and `verify-source`, a small Apple CryptoKit program (`mac/release/verify_source.swift`). Nothing third party is needed to check a signature, and no Python runs before the check.

- A downloaded zip is installed only if its SHA-256 matches `handsoff-source.sha256` **and** `handsoff-source.zip.sig` verifies. Otherwise the launcher keeps the installed version, or, with none installed, uses the zip inside the app (trusted because it shipped in the app). It never installs unverified source.
- `build.sh` signs with `mac/release/sign_source.py` (in a throwaway uv env with `cryptography`, wheels only), then checks the signature with the freshly built `verify-source`. Every build also runs `sign_source.py selftest`: a throwaway key must pass, and a changed file, another key and a broken signature must fail. That is the Mac-side test of the Swift code.
- `HANDSOFF_REQUIRE_SIGNING=1` (publishing runs) makes a missing key fail the build. `publish_release.py` refuses to publish without the `.sig`, and uploads the sig, then the zip, then the checksum, so an app checking mid-publish sees a mismatch and keeps its installed version.

Making the key (once, on your own Mac):

```sh
python3 -m venv /tmp/handsoff-key && /tmp/handsoff-key/bin/pip install cryptography
/tmp/handsoff-key/bin/python mac/release/make_signing_key.py
```

It writes the public key to `release_keys/handsoff-ed25519.pub` (commit it) and prints the private key once. Paste it into Settings > Secrets and variables > Actions > New repository secret, name `HANDSOFF_SIGNING_KEY`, then close the terminal. It is never saved to disk.

Key rotation: run `make_signing_key.py --force`, commit the new `.pub`, replace the secret. A new key needs a new DMG: apps built with the old key refuse new-key archives and stay on their installed version until the tester downloads the new app. If the private key may have leaked, rotate at once.

## Updates while the app is open

Every 30 minutes the open app reads `handsoff-source.sha256` (from `HANDSOFF_RELEASE_URL`, which bootstrap.sh exports) and compares it with its own `HANDSOFF_VERSION`. A newer sha that is not in `skip-version` shows the banner "Restart to update". The button writes `restart-request` in the support folder and exits web.py with code 75. bootstrap.sh sees the file plus code 75, deletes the file and runs itself again in the same process (the app keeps tracking it), so the normal path runs: download, SHA-256 and signature check, env, health check, rollback. web.py never downloads or installs anything. Code 75 without the file is treated like any other exit.

## Unsigned app and later notarization

The app itself uses an ad-hoc local signature, which does not identify a developer and does not pass Gatekeeper. After macOS blocks the app, users can open **System Settings > Privacy & Security**, scroll to **Security**, click **Open Anyway** next to HandsOff, and confirm. If that button is not shown, Control-click HandsOff in Applications, choose **Open**, and confirm. Browser-downloaded DMGs carry quarantine metadata; do not strip it or recommend `xattr` commands as the normal install path. The DMG download itself is not signed by a developer identity; the source updates after it are.

Later, a Developer ID Application certificate can replace the ad-hoc signature in `mac/release/build.sh`, with hardened runtime and timestamping, and a release workflow can submit the final DMG to Apple's notary service and staple its ticket. Windows is not built by this workflow; the data-directory override and hash-versioned release format keep that future port possible without claiming current compatibility.

## Local build

On an Apple silicon Mac with Xcode Command Line Tools:

```sh
mac/release/build.sh
```

The script cross-builds the universal native launcher, downloads checksummed `uv` binaries for both Mac architectures, and writes an unsigned disk image to `build/mac-universal/`. With `HANDSOFF_SIGNING_KEY` set it also writes `handsoff-source.zip.sig`. The self-hosted runner publishes the rolling beta release after the build succeeds.

## Test gate and CI runner

Both workflows run on the self-hosted Mac (`[self-hosted, macOS, ARM64]`).

- **Tests.** `mac-beta.yml` (job `test-build-publish`, test steps) and `tests.yml` build a throwaway venv under `$RUNNER_TEMP`, run `pip install -r requirements.txt` and `python -m playwright install chromium`, then `python tests/run_parallel.py -j 4` (every `test_*.py` in its own process, 4 at a time, longest first by `tests/timings.json`; same files `unittest discover` would find) with `HANDSOFF_NO_UPDATE=1` and `CI=1`. Checkout uses `fetch-depth: 0` because some tests compare against older commits.
- **Browser cache.** Chromium is cached in `~/Library/Caches/handsoff-ci-browsers` (set with `PLAYWRIGHT_BROWSERS_PATH`) and reused between runs. Delete that folder to force a fresh download.
- **Fork PRs.** `tests.yml` runs a pull request only when its head repository is this repository, so code from a fork never runs on the Mac. Do not add a `pull_request_target` trigger or approve fork runs.
- **Fast tier.** The `fast` job in `tests.yml` runs the modules listed in `tests/fast.txt` (no browser) on `ubuntu-latest`. It is optional and may not start when billing is blocked. Locally: `python -m unittest $(cat tests/fast.txt)`.
- **Runner account.** Run the runner service as its own macOS user that has no HandsOff profiles, no browser sign-ins and no personal files. Tests only use temp folders.
- **Release token.** `HANDSOFF_PUBLIC_RELEASE_TOKEN` is a fine-grained token with Contents read/write on `handsoff-releases` only.
- **Signing key.** On a publishing run the build step gets `HANDSOFF_SIGNING_KEY` (base64 of the 32-byte Ed25519 seed) and `HANDSOFF_REQUIRE_SIGNING=1`, so the build fails if the key is missing. Build-only runs get neither.

### Build-only run from a branch

1. Open the repository on GitHub, then **Actions > Build HandsOff Mac beta > Run workflow**.
2. Pick your branch in **Use workflow from**. Leave **publish** unchecked (it is ignored off `main` anyway).
3. The run tests, then builds. Nothing is published. Download the DMG from the run's **Artifacts** section (`HandsOff-build-only`, kept 7 days).

Only `main` publishes: automatically on a push, or by hand with **publish** checked.

### What only the repository owner can do

1. **Check the runner is online:** Settings > Actions > Runners. It must show Idle with the labels `self-hosted`, `macOS`, `ARM64`.
2. **Add the signing secret** (after the signing key script from the launcher work exists): Settings > Secrets and variables > Actions > New repository secret, name `HANDSOFF_SIGNING_KEY`, value the base64 seed. Until it is added, publishing runs fail on purpose.
3. **Protect `main`:** Settings > Branches > Add branch protection rule for `main`. Turn on **Require a pull request before merging**, **Require status checks to pass** (choose `test`), and leave **Allow force pushes** off.

## Disk use and deferred updates (R13)

After a launch succeeds, bootstrap.sh deletes browser folders under `browsers/<arch>` (names starting with chromium, ffmpeg, firefox or webkit) that none of the kept envs use. Each env records its folders in `.playwright-dirs` (from `playwright install --dry-run chromium`). If any kept env has no record, nothing is pruned. Nothing outside `browsers/`, `versions/` and `envs/` is touched, and `data/` never is.

When a freshly downloaded version needs a new Python env or browser and a working current version exists, bootstrap.sh prints `@@offer defer <sha>`. The app's "Start the current version now, update next time" button writes `defer-update` and restarts bootstrap, which starts the current version without downloading or preparing the update and removes the file, so the next launch installs it.

## What's new (R18)
package_source.py writes `release-notes.json` (merged PR titles only, newest first) into the signed source zip, so the SHA-256 and signature checks cover it and nothing extra is downloaded. After a real install the launcher prints `@@updated <old12> <new12>` just before `@@ready`.

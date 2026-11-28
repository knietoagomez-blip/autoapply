# Mac beta distribution

## User install

The `mac/release` launcher is a small universal SwiftUI app. One disk image works on Apple silicon and Intel Macs. It contains a matching `uv` binary for each architecture. On first open, the launcher downloads the current `beta` source archive from GitHub, checks the archive against its SHA-256 asset, installs Python 3.12 and the requirements, installs Playwright Chromium, and starts the dashboard. These downloads require an internet connection; the browser download is the largest part and may take several minutes.

Mutable data is stored in `~/Library/Application Support/HandsOff/data`. Runtime environments, browser binaries, and versioned source live alongside it but in separate folders. Each source release is installed in a hash-named directory. Requirements get a separate environment per source hash, so a failed dependency or browser update can fall back to the last working source and environment. The beta launcher does not use Git, and `updater.py` is disabled in release mode.

The first profile is created in the dashboard. Its details are edited in the Profile screen; PDF resume, transcript and cover letter uploads save directly into the private profile folder. Service keys are written to private `secrets.env` files with mode 0600. Do not put user data in a GitHub release or app bundle.

The Gmail Desktop OAuth client credential is bundled inside the Mac app because Google's token endpoint may require it. Google classifies Desktop clients as public: this credential can be extracted from the app and does not grant Gmail access on its own. Every person must still approve read-only access, and their OAuth tokens remain in their own Mac credential store. The source archive does not contain the credential.

## Merge-to-beta flow

`.github/workflows/mac-beta.yml` runs when `main` changes. It uses a self-hosted Apple silicon Mac runner to build one universal app, package only runtime files from that exact commit, and publish assets to a rolling prerelease tagged `beta` in the separate public `handsoff-releases` repository. GitHub does not charge Actions minutes for self-hosted runner jobs; you provide the Mac and keep it online for merges to publish. The private source repository is not made public. The launcher downloads the latest source archive on each open, verifies the checksum, and installs it without replacing the app or touching profile data. Thus a merge to `main` becomes a source update on the next app launch.

Before publishing, add the Google Desktop OAuth client secret to the private `autoapply` repository's Actions secrets as `HANDSOFF_GOOGLE_CLIENT_SECRET`; the workflow embeds it in the public Mac app bundle, not the source archive. Since this is a public Desktop client credential, treat it as non-confidential and never use a Web client secret here.

The public `knietoagomez-blip/handsoff-releases` repository and initial `beta` release now exist. The installed app checks that release for updated source each time it opens. Automatic publishing after future merges still needs setup: create a fine-grained token with Contents read/write on only the release repository and add it to the private `autoapply` repository under Settings > Secrets and variables > Actions as `HANDSOFF_PUBLIC_RELEASE_TOKEN`. Then add a repository-level self-hosted runner under Settings > Actions > Runners, choose macOS and Apple silicon, run GitHub's setup commands on your Mac, and install the runner as a service. The runner's registration token expires after one hour; create it only when you're ready to configure the runner.

No Apple certificate, paid Apple membership, or GitHub-hosted runner minutes are required for beta publishing. GitHub Releases are public downloads. The existing [tests workflow](../.github/workflows/tests.yml) still uses GitHub-hosted Ubuntu runners for pull requests and pushes to `main`, so those test jobs use included minutes and may be billed after the allowance is used. GitHub says self-hosted runners are free to use with Actions, while you provide the machine; see [self-hosted runner documentation](https://docs.github.com/en/actions/concepts/runners/self-hosted-runners) and [adding a runner](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/add-runners).

## Unsigned beta and later signing

Builds use an ad-hoc local signature, which does not identify a developer and does not pass Gatekeeper. After macOS blocks the app, users can open **System Settings > Privacy & Security**, scroll to **Security**, click **Open Anyway** next to HandsOff, and confirm. If that button is not shown, Control-click HandsOff in Applications, choose **Open**, and confirm. Browser-downloaded DMGs carry quarantine metadata; do not strip it or recommend `xattr` commands as the normal install path. The SHA-256 file catches incomplete or corrupted transfers; because it is hosted beside the source archive on GitHub, it is not an independent developer-identity signature.

The build script has a clear signing point in `mac/release/build.sh`. Later, a Developer ID Application certificate can replace the ad-hoc signature, with hardened runtime and timestamping, and a release workflow can submit the final DMG to Apple's notary service and staple its ticket. Until then, the beta remains usable through Apple's one-time user-confirmed Open flow. Windows is not built by this workflow; the data-directory override and hash-versioned release format keep that future port possible without claiming current compatibility.

## Local build

On an Apple silicon Mac with Xcode Command Line Tools:

```sh
mac/release/build.sh
```

The script cross-builds the universal native launcher, downloads checksummed `uv` binaries for both Mac architectures, and writes an unsigned disk image to `build/mac-universal/`. The self-hosted runner publishes the rolling beta release after the build succeeds.

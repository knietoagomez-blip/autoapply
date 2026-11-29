# Public or private repo

The repo can be public or private. One setting tells CI which Macs to use, so going either way is quick.

## Going public
1. Merge the PR that added this file (CI picks its Mac from `MAC_RUNNER`, personal details scrubbed from current files).
2. Settings > Secrets and variables > Actions > Variables: add `MAC_RUNNER` = `["macos-latest"]`. CI now uses GitHub's own Macs, free on a public repo.
3. Settings > Actions > Runners: **Remove** both self-hosted runners (handsoff-mac, handsoff-mac-2), then stop their services on the Mac (`cd ~/actions-runner && ./svc.sh stop && ./svc.sh uninstall`, same in `~/actions-runner-2`). A public repo must never have a self-hosted runner: a stranger's PR could run code on that Mac.
4. Settings > Actions > General > Fork pull request workflows: "Require approval for all external contributors".
5. Your GitHub email settings: turn on "Keep my email addresses private" and "Block command line pushes that expose my email", and set `git config --global user.email` to your `...@users.noreply.github.com` address. Old commits keep the old email.
6. Settings > General > Danger Zone > Change visibility > Public.

## Going private again
1. Settings > General > Danger Zone > Change visibility > Private. Anything cloned or forked while public stays out there; stars and watchers reset.
2. Re-register the self-hosted runners (Settings > Actions > Runners > New self-hosted runner, the same token step as the first time) in `~/actions-runner` and `~/actions-runner-2`.
3. Delete the `MAC_RUNNER` variable. CI goes back to the self-hosted Macs (private repos pay for GitHub's Macs).

## Rules
- `MAC_RUNNER` unset = self-hosted Macs. Never unset it while the repo is public.
- Secrets (`HANDSOFF_SIGNING_KEY`, `HANDSOFF_GOOGLE_CLIENT_SECRET`, `HANDSOFF_PUBLIC_RELEASE_TOKEN`) stay hidden on a public repo and are never given to fork PRs.
- No names, schools or personal details in code, docs or tests. Personal touches go in the person's own profile.yaml (for example `greeting:`).

#!/usr/bin/env python3
"""Replace assets on the public rolling beta release without a GitHub-hosted runner."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OWNER = "knietoagomez-blip"
REPO = "handsoff-releases"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
# Upload order matters: an app that checks for updates mid-publish sees a new signature with an
# old zip (or a new zip with an old checksum), refuses it and keeps its installed version.
ASSETS = (
    "HandsOff-macos-universal.dmg",
    "handsoff-source.zip.sig",
    "handsoff-source.zip",
    "handsoff-source.sha256",
)


class GitHub:
    def __init__(self, token):
        self.token = token

    def request(self, url, method="GET", body=None, content_type="application/vnd.github+json"):
        data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        request = urllib.request.Request(url, data=data, method=method, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": content_type,
            "User-Agent": "HandsOff-release-publisher",
        })
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()


def main():
    token = os.environ.get("HANDSOFF_PUBLIC_RELEASE_TOKEN", "")
    if not token:
        raise SystemExit("Set HANDSOFF_PUBLIC_RELEASE_TOKEN as a GitHub Actions secret.")
    asset_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "build/mac-universal")
    for name in ASSETS:
        if not (asset_dir / name).is_file():
            raise SystemExit(f"Missing release file: {asset_dir / name}")

    gh = GitHub(token)
    code, payload = gh.request(f"{API}/releases/tags/beta")
    if code == 404:
        code, payload = gh.request(f"{API}/releases", "POST", {
            "tag_name": "beta", "target_commitish": "main", "name": "HandsOff Mac beta",
            "body": "Universal Mac beta (app not notarized; source updates signed). Updated automatically from the private source repository.",
            "prerelease": True,
        })
    elif code != 200:
        raise SystemExit(f"Couldn't read the public beta release (HTTP {code}).")
    if code not in (200, 201):
        raise SystemExit(f"Couldn't create the public beta release (HTTP {code}).")
    release = json.loads(payload)
    release_id = release["id"]

    # Update its description with the exact private-source revision that produced the build.
    revision = os.environ.get("GITHUB_SHA", "local build")
    code, _ = gh.request(f"{API}/releases/{release_id}", "PATCH", {
        "name": "HandsOff Mac beta",
        "body": f"Universal Mac beta built from private autoapply revision {revision}. The app is not notarized; source updates are signed with the HandsOff release key. New main merges replace these assets.",
        "prerelease": True,
    })
    if code != 200:
        raise SystemExit(f"Couldn't update beta release notes (HTTP {code}).")
    code, payload = gh.request(f"{API}/releases/{release_id}/assets?per_page=100")
    if code != 200:
        raise SystemExit(f"Couldn't list old beta assets (HTTP {code}).")
    existing = {item["name"]: item["id"] for item in json.loads(payload)}
    upload_base = release["upload_url"].split("{", 1)[0]
    for name in ASSETS:  # replace one asset at a time, in ASSETS order
        if name in existing:
            code, _ = gh.request(f"{API}/releases/assets/{existing[name]}", "DELETE")
            if code not in (204, 404):
                raise SystemExit(f"Couldn't replace beta asset {name} (HTTP {code}).")
        url = upload_base + "?" + urllib.parse.urlencode({"name": name})
        code, payload = gh.request(url, "POST", (asset_dir / name).read_bytes(), "application/octet-stream")
        if code != 201:
            raise SystemExit(f"Couldn't upload {name} (HTTP {code}): {payload.decode(errors='replace')[:300]}")
        print(f"Published {name}")


if __name__ == "__main__":
    main()

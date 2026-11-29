"""R18: "What's new" list. Merged PR titles only, never bodies or author names (stdlib only).

In release mode the list is made when the source zip is packaged and rides inside the signed zip
(release-notes.json next to web.py). From a git checkout it is read from the first-parent history.
"""
import json
import os
import re
import subprocess
from pathlib import Path

FILE = "release-notes.json"
MERGE = re.compile(r"^Merge pull request #(\d+) from \S+")
SQUASH = re.compile(r"^(.*?)\s*\(#(\d+)\)\s*$")
_cache = {}


def _clean(text):
    return " ".join(str(text or "").split())[:120].strip()


def from_git(root, limit=60):
    """Newest first: [{"sha": 12 hex, "pr": int or None, "title": str}]."""
    try:
        out = subprocess.run(["git", "-C", str(root), "log", "--first-parent", f"-n{int(limit)}",
                              "--format=%H%x00%s%x00%b%x1e"],
                             capture_output=True, text=True, timeout=30, check=True).stdout
    except Exception:
        return []
    entries = []
    for chunk in out.split("\x1e"):
        parts = chunk.strip("\n").split("\x00")
        if len(parts) < 2 or not parts[0].strip():
            continue
        sha, subject = parts[0].strip(), parts[1].strip()
        body = parts[2] if len(parts) > 2 else ""
        pr = None
        m = MERGE.match(subject)
        if m:
            pr = int(m.group(1))
            title = next((l.strip() for l in body.splitlines() if l.strip()), "")
        else:
            s = SQUASH.match(subject)
            if s and s.group(1).strip():
                title, pr = s.group(1), int(s.group(2))
            else:
                title = subject
        title = _clean(title)
        if title:
            entries.append({"sha": sha[:12], "pr": pr, "title": title})
    return entries


def write(path, entries):
    Path(path).write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")


def read(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [{"sha": str(e["sha"])[:12], "pr": e.get("pr") if isinstance(e.get("pr"), int) else None,
             "title": _clean(e["title"])}
            for e in data if isinstance(e, dict) and e.get("sha") and _clean(e.get("title"))]


def since(entries, seen_sha):
    """Entries newer than seen_sha (entries are newest first). Unknown = newest 10. None = nothing."""
    if not seen_sha:
        return []
    seen = str(seen_sha)
    for i, e in enumerate(entries):
        if e["sha"].startswith(seen) or seen.startswith(e["sha"]):
            return list(entries[:i])
    return list(entries[:10])


def release_mode():
    return os.environ.get("HANDSOFF_RELEASE_MODE") == "1"


def current(web_root):
    try:
        root = Path(web_root)
        if release_mode():
            return read(root / FILE)
        key = str(root)
        if key not in _cache:
            _cache[key] = from_git(root)
        return _cache[key]
    except Exception:
        return []


def version(web_root):
    if release_mode():
        v = os.environ.get("HANDSOFF_VERSION", "").strip()
        return v[:12] or None
    try:
        out = subprocess.run(["git", "-C", str(web_root), "rev-parse", "HEAD"], capture_output=True,
                             text=True, timeout=10, check=True).stdout.strip()
        return out[:12] or None
    except Exception:
        return None


def handle_get(web, name, args):
    root = Path(web.__file__).resolve().parent
    return {"version": version(root), "entries": current(root)}

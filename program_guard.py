"""Keeps Programs and Scholarships links out of auto-apply (T51).

apply.py asks is_program(url) before it adds a tracker row or opens a browser. A link saved in the
Programs tab or the Scholarships screen (as `url` or `source_url`, any profile) is refused: those are
applied to by hand. Read-only: the database is opened with mode=ro and never created here.
Stdlib only, and it does not import programs.py or scholarships.py.
"""
import sqlite3
import os
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent
DATA_ROOT = Path(os.environ.get("HANDSOFF_DATA_DIR", ROOT)).expanduser()
DB = DATA_ROOT / "data" / "programs.db"
REFUSAL = "listed in Programs or Scholarships, apply to it by hand"
TABLES = ("programs", "scholarships", "scholarship_queue")  # any may be missing: each is made by its own feature
TRACKING = {"ref", "refid", "src", "source", "trk", "trackingid", "gclid", "fbclid", "msclkid", "gh_src",
            "lever-source", "lever-origin", "iis", "iisn", "mode", "sid", "share"}


class GuardError(SystemExit):
    """Saved links exist but can't be read: stop rather than risk applying to one."""


def clean(url):
    """The same address for the same page: https, lower-case host without www., no fragment, no tracking
    parameters (utm_*, ref, source...), remaining parameters sorted, no trailing slash."""
    try:
        s = urlsplit((url or "").strip())
    except ValueError:
        return (url or "").strip()
    host = (s.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if s.port and s.port not in (80, 443):
        host = f"{host}:{s.port}"
    q = sorted((k, v) for k, v in parse_qsl(s.query, keep_blank_values=True)
               if not k.lower().startswith(("utm_", "mc_")) and k.lower() not in TRACKING)
    path = s.path.rstrip("/") or ""
    return urlunsplit(("https", host, path, urlencode(q), ""))


def links(db=None):
    """Every cleaned program and scholarship link, or an empty set when there's no database yet."""
    db = Path(db or DB)
    if not db.exists():
        return set()
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=15)
        try:
            out = set()
            have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in TABLES:
                if table in have:
                    for u, s in con.execute(f"SELECT url, source_url FROM {table}"):
                        out |= {clean(x) for x in (u, s) if x}
            return out
        finally:
            con.close()
    except sqlite3.Error as e:
        raise GuardError(f"Can't read {db} to check for Programs and Scholarships links ({e}). Not applying to anything. "
                         "Fix or move that file, then run again.")


def is_program(url, known=None):
    return clean(url) in (links() if known is None else known)

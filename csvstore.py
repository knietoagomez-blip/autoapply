"""Reading and writing tracker.csv, shared by tracker.py and web.py.

Does not import paths.py (web.py serves several people; see CLAUDE.md).
Saving keeps columns this code doesn't know about, keeps the file's column order,
and swaps in a finished temp file, so a failed save leaves the old tracker as it was.
"""
import csv
import os
import re
import tempfile
import threading
from pathlib import Path

COLS = ["firm", "desk", "title", "location", "posted", "url", "status", "notes", "found"]
# Filled in by the person in the web app, never by a run. Optional: an old tracker gets them
# only when someone first flags a job or writes a note. favorite = "yes"/blank, outcome and role: job_labels.py.
USER_COLS = ["interviewing", "my_notes", "closes", "favorite", "outcome", "role"]

# Every tracker status, in one place. apply.py, web.py and tracker_review.py read these.
# "submitted?" = she pressed Submit herself on the review page, "check" = Submit clicked but no
# confirmation seen. Both are possibly sent: no run picks them up again.
BASE_STATUSES = ("new", "reviewed", "submitted", "submitted?", "check", "manual", "skipped", "error", "retry_later")
GATED_STATUSES = ("review", "ineligible")  # only used when require_approval is on
STATUSES = BASE_STATUSES + GATED_STATUSES

_LOCK = threading.Lock()
_WRITING = set()  # temp files this process is writing right now


class TrackerError(ValueError):
    """The tracker file is damaged. It is left exactly as it is until a person fixes it."""

    def __init__(self, f, line, problem):
        super().__init__(f"{f} line {line}: {problem} Nothing was saved. Fix that line, then try again.")


def _read(f):
    """(header, rows) of an existing file, or TrackerError naming the first bad line."""
    start = 1
    try:
        with f.open(newline="", encoding="utf-8-sig") as fh:
            reader = csv.reader(fh)
            header = next(reader, [])
            repeated = sorted({c for c in header if header.count(c) > 1})
            if repeated:
                raise TrackerError(f, 1, f"two columns are both named {', '.join(map(repr, repeated))}.")
            rows, start = [], reader.line_num + 1
            for cells in reader:
                if len(cells) > len(header):
                    raise TrackerError(f, start, f"{len(cells)} cells, but there are only {len(header)} columns.")
                if cells:
                    row = dict(zip(header, cells + [""] * (len(header) - len(cells))))
                    for c in COLS:
                        row.setdefault(c, "")
                    rows.append(row)
                start = reader.line_num + 1
            return header, rows
    except csv.Error as e:
        raise TrackerError(f, start, f"can't be read as CSV ({e}).") from e
    except UnicodeDecodeError as e:
        line = f.read_bytes()[: _bad_byte(f)].count(b"\n") + 1
        raise TrackerError(f, line, "isn't UTF-8 text (re-save the file as CSV UTF-8).") from e


def _bad_byte(f):
    try:
        f.read_bytes().decode("utf-8")
    except UnicodeDecodeError as e:
        return e.start
    return 0


def load_rows(f):
    """Every row with every column in the file. Base columns missing from an old file come back empty."""
    f = Path(f)
    return _read(f)[1] if f.exists() else []


def _running(pid):
    if os.name != "posix":
        return True  # can't check safely, so leave the file alone
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _remove_leftovers(f):
    """Temp files from saves that were killed. A save that is still going keeps its file."""
    ours = re.compile(re.escape(f.name) + r"\.(\d+)-[a-z0-9_]+\.tmp")
    with _LOCK:
        for other in f.parent.iterdir():
            m = ours.fullmatch(other.name)
            if other.name == f.name + ".tmp":  # the name the web app used before this file existed
                stale = True
            elif m:
                pid = int(m.group(1))
                stale = other not in _WRITING if pid == os.getpid() else not _running(pid)
            else:
                continue
            if stale:
                try:
                    other.unlink()
                except OSError:
                    pass


def save_rows(rows, f, user_cols=False):
    """Write rows. USER_COLS are taken from the file as it is now, so a run that loaded the
    tracker minutes ago can't undo a flag or note made in the web app meanwhile.
    Only the web app's note/flag save passes user_cols=True to write its own values."""
    f = Path(f).resolve()
    # reading first means a damaged file raises here and is never written over
    header, disk = _read(f) if f.exists() else ([], [])
    fields = list(header)
    if not user_cols:
        now = {}
        for d in disk:
            now.setdefault(d.get("url", ""), d)
        for r in rows:
            d = now.get(r.get("url", ""))
            if d is not None:
                for c in USER_COLS:
                    if c in header:
                        r[c] = d[c]
    for name in COLS + [k for r in rows for k in r]:
        if name not in fields:
            fields.append(name)
    mode = f.stat().st_mode & 0o777 if f.exists() else 0o644
    with _LOCK:
        fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=f"{f.name}.{os.getpid()}-", suffix=".tmp")
        _WRITING.add(Path(tmp))
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, restval="")
            w.writeheader()
            w.writerows(rows)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, f)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
        _WRITING.discard(Path(tmp))
    _remove_leftovers(f)  # only reached when the save worked

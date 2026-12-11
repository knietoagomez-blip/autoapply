"""Programs: fellowships, ambassador roles, accelerators, insight, leadership and diversity programs (T51).

Tracking only. Nothing here is ever queued for auto-apply: apply.py, find_jobs.py and the form fillers
never import this module (test_programs.py checks), and its rows live in their own SQLite file,
data/programs.db (git-ignored), not in any tracker.csv.

Rows come from two CSV files per profile (kind "program" or "internship"), usually kept in
profiles/<name>/programs/. import_file() checks the header, checks every row, then upserts on
(profile, kind, organization, name), case-insensitive. The CSV fields are overwritten on each import;
my_status / my_notes / submitted_at are the person's own and never touched by an import.
"""
import csv
import re
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

COLUMNS = ["name", "organization", "type", "url", "application_platform", "deadline", "eligibility",
           "paid", "hours_per_week", "notes", "status", "source_url", "priority"]
KINDS = ["program", "internship"]
TYPES = ["ambassador", "fellowship", "insight", "accelerator", "leadership", "diversity"]
STATUSES = ["open", "opening_soon", "closed_monitor", "already_applied", "already_member"]
PRIORITIES = ["apply_now", "apply_soon", "needs_my_check", "monitor"]  # also the default sort order
MY_STATUSES = ["not_started", "in_progress", "submitted", "declined", "not_eligible"]
DEADLINE_WORDS = ["rolling", "Needs Verification"]  # after real dates, in this order
REQUIRED = ["name", "organization"]
LINKS = ["url", "source_url"]
CHOICES = {"type": TYPES, "status": STATUSES, "priority": PRIORITIES}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LOCK = threading.Lock()  # the web server is threaded; one write at a time

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS programs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  profile TEXT NOT NULL, kind TEXT NOT NULL, key_org TEXT NOT NULL, key_name TEXT NOT NULL,
  {", ".join(c + " TEXT NOT NULL DEFAULT ''" for c in COLUMNS)},
  file_order INTEGER NOT NULL DEFAULT 0, imported_at TEXT NOT NULL DEFAULT '', source_file TEXT NOT NULL DEFAULT '',
  missing_from_latest_import INTEGER NOT NULL DEFAULT 0,
  my_status TEXT NOT NULL DEFAULT 'not_started', my_notes TEXT NOT NULL DEFAULT '', submitted_at TEXT NOT NULL DEFAULT '',
  UNIQUE (profile, kind, key_org, key_name))
"""


class HeaderError(ValueError):
    """The file's header isn't the 13 columns in order. Nothing was written."""

    def __init__(self, found):
        self.found = found
        super().__init__("Wrong columns. Expected: " + ", ".join(COLUMNS) + ". Found: " + ", ".join(found))


def db_path(root):
    return Path(root) / "data" / "programs.db"


def connect(path):
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=15)
    con.row_factory = sqlite3.Row
    con.execute(SCHEMA)
    return con


def key_of(org, name):
    return (org or "").strip().casefold(), (name or "").strip().casefold()


def guess_kind(filename):
    return "internship" if "internship" in Path(filename).name.lower() else "program"


# ---------- reading and checking a file ----------

def read_csv(path):
    """(header, [(row number, [values])]). Row numbers count the header as row 1. Strips a BOM."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        lines = list(csv.reader(fh))
    if not lines:
        raise HeaderError([])
    header = [h.strip() for h in lines[0]]
    if header != COLUMNS:
        raise HeaderError(header)
    return header, [(i, vals) for i, vals in enumerate(lines[1:], start=2) if any(v.strip() for v in vals)]


def deadline_ok(v):
    if v in DEADLINE_WORDS:
        return True
    if not DATE_RE.match(v):
        return False
    try:
        date.fromisoformat(v)
        return True
    except ValueError:
        return False


def check_row(rec):
    """[(field, value, reason)] for every broken field; [] = the row is fine."""
    bad = []
    for f in REQUIRED:
        if not rec[f]:
            bad.append((f, rec[f], "required, is empty"))
    if rec["type"] not in TYPES:
        bad.append(("type", rec["type"], "type must be one of: " + ", ".join(TYPES)))
    for f in LINKS:
        if not rec[f].startswith("https://"):
            bad.append((f, rec[f], "url must start with https://"))
    if not deadline_ok(rec["deadline"]):
        bad.append(("deadline", rec["deadline"], "date must be YYYY-MM-DD (a real date), rolling or Needs Verification"))
    if rec["status"] not in STATUSES:
        bad.append(("status", rec["status"], "status must be one of: " + ", ".join(STATUSES)))
    if rec["priority"] not in PRIORITIES:
        bad.append(("priority", rec["priority"], "priority must be one of: " + ", ".join(PRIORITIES)))
    return bad


def parse(path):
    """(good records in file order, rejected [{row, field, value, reason}]). Raises HeaderError."""
    _, lines = read_csv(path)
    good, rejected, seen = [], [], {}
    for n, vals in lines:
        if len(vals) != len(COLUMNS):
            rejected.append({"row": n, "field": "", "value": "", "reason": f"has {len(vals)} columns, expected {len(COLUMNS)}"})
            continue
        rec = {c: v.strip() for c, v in zip(COLUMNS, vals)}
        bad = check_row(rec)
        if bad:
            rejected += [{"row": n, "field": f, "value": v, "reason": why} for f, v, why in bad]
            continue
        k = key_of(rec["organization"], rec["name"])
        if k in seen:
            rejected.append({"row": n, "field": "name", "value": rec["name"], "reason": f"duplicate of row {seen[k]}, first one kept"})
            continue
        seen[k] = n
        rec["file_order"] = len(good)
        good.append(rec)
    return good, rejected


# ---------- import ----------

def import_file(db, profile, kind, path, dry_run=False, now=None):
    """Import one CSV for one profile and kind. Returns the summary dict. Raises HeaderError (nothing written).

    db: a path, or an open connection (tests). dry_run: same checks and counts, nothing saved."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    if not profile:
        raise ValueError("No profile given")
    good, rejected = parse(path)  # before touching the database: a bad header writes nothing
    stamp = now or datetime.now().isoformat(timespec="seconds")
    own = not isinstance(db, sqlite3.Connection)
    if own and dry_run and not Path(db).exists():
        con = connect(":memory:")  # a dry run never creates the file
    else:
        con = connect(db) if own else db
    out = {"profile": profile, "kind": kind, "file": Path(path).name, "dry_run": bool(dry_run),
           "inserted": 0, "updated": 0, "unchanged": 0, "moved": 0, "rejected": rejected,
           "missing": [], "moved_rows": []}
    other = "internship" if kind == "program" else "program"
    with LOCK:
        try:
            con.execute("BEGIN IMMEDIATE")
            have = {(r["key_org"], r["key_name"]): r for r in
                    con.execute("SELECT * FROM programs WHERE profile=? AND kind=?", (profile, kind))}
            elsewhere = {(r["key_org"], r["key_name"]): r for r in
                         con.execute("SELECT * FROM programs WHERE profile=? AND kind=?", (profile, other))}
            seen = set()
            for rec in good:
                k = key_of(rec["organization"], rec["name"])
                seen.add(k)
                csv_vals = [rec[c] for c in COLUMNS]
                if k in have:
                    old = have[k]
                    same = [old[c] for c in COLUMNS] == csv_vals and old["file_order"] == rec["file_order"] \
                        and not old["missing_from_latest_import"]
                    if same:
                        out["unchanged"] += 1
                        continue
                    con.execute(f"UPDATE programs SET {', '.join(c + '=?' for c in COLUMNS)}, file_order=?, imported_at=?, "
                                "source_file=?, missing_from_latest_import=0 WHERE id=?",
                                csv_vals + [rec["file_order"], stamp, out["file"], old["id"]])
                    out["updated"] += 1
                    continue
                mine = ("not_started", "", "")
                if k in elsewhere:  # moved from the other file: keep the person's own fields
                    old = elsewhere[k]
                    mine = (old["my_status"], old["my_notes"], old["submitted_at"])
                    con.execute("DELETE FROM programs WHERE id=?", (old["id"],))
                    out["moved"] += 1
                    out["moved_rows"].append({"organization": rec["organization"], "name": rec["name"], "from": other})
                else:
                    out["inserted"] += 1
                con.execute(f"INSERT INTO programs (profile, kind, key_org, key_name, {', '.join(COLUMNS)}, file_order, "
                            "imported_at, source_file, my_status, my_notes, submitted_at) VALUES "
                            f"({', '.join('?' * (len(COLUMNS) + 10))})",
                            [profile, kind, *k, *csv_vals, rec["file_order"], stamp, out["file"], *mine])
            for k, r in have.items():
                if k not in seen:  # never deleted: Jeremy moves rows between files
                    if not r["missing_from_latest_import"]:
                        con.execute("UPDATE programs SET missing_from_latest_import=1 WHERE id=?", (r["id"],))
                    out["missing"].append({"organization": r["organization"], "name": r["name"]})
            if dry_run:
                con.rollback()
            else:
                con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            if own:
                con.close()
    out["flagged_missing"] = len(out["missing"])
    out["rejected_rows"] = len({r["row"] for r in rejected})
    out["ok"] = not rejected
    return out


def summary_text(out):
    """Counts and the rejected rows. Never prints notes or eligibility text."""
    lines = [("DRY RUN, nothing saved. " if out["dry_run"] else "") +
             f"{out['file']} as {out['kind']} for {out['profile']}: "
             f"{out['inserted']} inserted, {out['updated']} updated, {out['unchanged']} unchanged, "
             f"{out['rejected_rows']} rejected, {out['flagged_missing']} flagged missing"
             + (f", {out['moved']} moved from the other file" if out["moved"] else "")]
    for r in out["rejected"]:
        lines.append(f"  row {r['row']}: {r['field'] or '(row)'} = {r['value']!r}: {r['reason']}")
    for m in out["missing"]:
        lines.append(f"  not in this file any more (kept, flagged): {m['organization']} / {m['name']}")
    for m in out["moved_rows"]:
        lines.append(f"  moved from {m['from']}: {m['organization']} / {m['name']}")
    return "\n".join(lines)


# ---------- reading and editing ----------

def _deadline_rank(v):
    if DATE_RE.match(v or ""):
        return (0, v)
    return (1 + (DEADLINE_WORDS.index(v) if v in DEADLINE_WORDS else len(DEADLINE_WORDS)), "")


def sort_key(r):
    """The optional "priority first" order (the page's default is file order): priority, then dated deadlines (soonest first), rolling, Needs Verification, then file order."""
    p = r["priority"]
    return (PRIORITIES.index(p) if p in PRIORITIES else len(PRIORITIES), _deadline_rank(r["deadline"]), r["file_order"])


PUBLIC = ["id", "kind", *COLUMNS, "file_order", "imported_at", "source_file", "missing_from_latest_import",
          "my_status", "my_notes", "submitted_at"]


def list_rows(db, profile, kind=None):
    if not Path(db).exists():
        return []
    con = connect(db)
    try:
        q, a = "SELECT * FROM programs WHERE profile=?", [profile]
        if kind:
            q, a = q + " AND kind=?", a + [kind]
        rows = [{c: r[c] for c in PUBLIC} for r in con.execute(q, a)]
    finally:
        con.close()
    for r in rows:
        r["missing_from_latest_import"] = bool(r["missing_from_latest_import"])
    return sorted(rows, key=lambda r: (KINDS.index(r["kind"]), r["file_order"]))  # the CSV's own order


def annotate(db, profile, row_id, my_status=None, my_notes=None, submitted_at=None):
    """Change only the person's own fields. Returns the row."""
    sets, args = [], []
    if my_status is not None:
        if my_status not in MY_STATUSES:
            raise ValueError("my_status must be one of: " + ", ".join(MY_STATUSES))
        sets.append("my_status=?"), args.append(my_status)
    if my_notes is not None:
        if not isinstance(my_notes, str) or len(my_notes) > 4000:
            raise ValueError("Notes must be text, at most 4000 characters")
        sets.append("my_notes=?"), args.append(my_notes.strip())
    if submitted_at is not None:
        if submitted_at and not (DATE_RE.match(submitted_at) and deadline_ok(submitted_at)):
            raise ValueError("Submitted date must be YYYY-MM-DD")
        sets.append("submitted_at=?"), args.append(submitted_at)
    if not sets:
        raise ValueError("Nothing to change")
    if not Path(db).exists():
        raise KeyError("No such program")
    with LOCK:
        con = connect(db)
        try:
            cur = con.execute(f"UPDATE programs SET {', '.join(sets)} WHERE id=? AND profile=?", args + [int(row_id), profile])
            if not cur.rowcount:
                raise KeyError("No such program")
            con.commit()
            r = con.execute("SELECT * FROM programs WHERE id=?", (int(row_id),)).fetchone()
        finally:
            con.close()
    out = {c: r[c] for c in PUBLIC}
    out["missing_from_latest_import"] = bool(out["missing_from_latest_import"])
    return out


def add_one(root, profile, rec, now=None):
    """M3: add one program by hand (the Suggested early programs card). Same checks as an import. Returns (row, created).

    rec: the 13 columns (missing ones blank). kind is always "program". A program already there (same organization and name,
    in Programs or Internships) is left exactly as it is, with the person's own fields: adding twice changes nothing."""
    if not profile:
        raise ValueError("No profile given")
    full = {c: str((rec or {}).get(c) or "").strip() for c in COLUMNS}
    bad = check_row(full)
    if bad:
        raise ValueError(f"{bad[0][0]}: {bad[0][2]}")
    k = key_of(full["organization"], full["name"])
    stamp = now or datetime.now().isoformat(timespec="seconds")
    con = connect(db_path(root))
    try:
        with LOCK:
            con.execute("BEGIN IMMEDIATE")
            try:
                old = con.execute("SELECT * FROM programs WHERE profile=? AND key_org=? AND key_name=?", (profile, *k)).fetchone()
                if old is None:
                    top = con.execute("SELECT COALESCE(MAX(file_order), -1) FROM programs WHERE profile=? AND kind='program'",
                                      (profile,)).fetchone()[0]
                    con.execute(f"INSERT INTO programs (profile, kind, key_org, key_name, {', '.join(COLUMNS)}, file_order, "
                                "imported_at, source_file, my_status, my_notes, submitted_at) VALUES "
                                f"({', '.join('?' * (len(COLUMNS) + 10))})",
                                [profile, "program", *k, *[full[c] for c in COLUMNS], top + 1, stamp, "added by hand",
                                 "not_started", "", ""])
                    old = con.execute("SELECT * FROM programs WHERE profile=? AND key_org=? AND key_name=?", (profile, *k)).fetchone()
                    created = True
                else:
                    created = False
                con.commit()
            except BaseException:
                con.rollback()
                raise
        out = {c: old[c] for c in PUBLIC}
        out["missing_from_latest_import"] = bool(out["missing_from_latest_import"])
        return out, created
    finally:
        con.close()


# ---------- web app routes (webext.ROUTES) ----------

def _files(web, name):
    d = Path(web.folder(name)) / "programs"
    return sorted(p.name for p in d.glob("*.csv")) if d.is_dir() else []


def handle_list(web, name, args):
    web.folder(name)  # KeyError for an unknown person
    return {"rows": list_rows(db_path(web.DATA_ROOT), name), "files": _files(web, name),
            "folder": "programs/" if name == web.ROOT_NAME else f"profiles/{name}/programs/",
            "types": TYPES, "statuses": STATUSES, "priorities": PRIORITIES, "my_statuses": MY_STATUSES}


def handle_annotate(web, name, body):
    web.folder(name)
    fields = {k: body[k] for k in ("my_status", "my_notes", "submitted_at") if k in body}
    if "id" not in body:
        raise ValueError("No program id")
    try:
        row_id = int(body["id"])
    except (TypeError, ValueError):
        raise ValueError("Bad program id")
    return {"row": annotate(db_path(web.DATA_ROOT), name, row_id, **fields)}


def handle_import(web, name, body):
    """Re-import one CSV from the person's programs/ folder (named, never a path)."""
    files = _files(web, name)
    f = body.get("file")
    if f not in files:
        raise ValueError("Pick a .csv file from the programs folder")
    kind = body.get("kind") or guess_kind(f)
    try:
        out = import_file(db_path(web.DATA_ROOT), name, kind, Path(web.folder(name)) / "programs" / f)
    except HeaderError as e:
        raise ValueError(str(e))
    return {"summary": out, "text": summary_text(out)}

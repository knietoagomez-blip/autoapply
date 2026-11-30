"""Scholarships (Phase 1). Tracking only.

Nothing here is ever queued for auto-apply: apply.py, find_jobs.py and the form fillers never import this
module (test_scholarships.py checks). The rows live in two tables of their own inside data/programs.db
(git-ignored), made with CREATE TABLE IF NOT EXISTS, so an existing Programs database just gains them.

  scholarships        one row per opportunity (profile, organization, name, case-insensitive)
  scholarship_cycles  one row per opportunity per year

Rows come from a CSV with the COLUMNS header, one line per opportunity and year. import_file() checks the
header, checks every row, then upserts. The CSV fields are overwritten on each import; my_status / my_notes /
submitted_at are the person's own and never touched by an import. Nothing is ever deleted: what a new file no
longer holds is flagged (rows accepted from discovery aren't: no CSV ever held them). When one file has several years of an opportunity, the newest year's row gives the
opportunity's own fields (url, award, eligibility...).
"""
import csv
import re
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

OPPORTUNITY = ["organization", "name", "url", "source_url", "award_min", "award_max", "award_type",
               "renewable", "need_based", "recommendations", "eligibility", "notes"]
CYCLE = ["deadline", "status", "priority", "last_verified"]
MINE = ["my_status", "my_notes", "submitted_at"]
COLUMNS = ["organization", "name", "cycle_year", "url", "source_url", "award_min", "award_max", "award_type",
           "renewable", "need_based", "recommendations", "eligibility", "notes",
           "deadline", "status", "priority", "last_verified"]
AWARD_TYPES = ["cash", "noncash", "fellowship"]
YES_NO = ["yes", "no", ""]  # "" = not known
STATUSES = ["open", "opening_soon", "closed_monitor"]
PRIORITIES = ["apply_now", "apply_soon", "needs_my_check", "monitor"]
MY_STATUSES = ["not_started", "in_progress", "submitted", "declined", "not_eligible"]
DEADLINE_WORDS = ["rolling", "Needs Verification"]
REQUIRED = ["organization", "name"]
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LOCK = threading.Lock()  # the web server is threaded; one write at a time


def _text(cols):
    return ", ".join(c + " TEXT NOT NULL DEFAULT ''" for c in cols)


SCHEMA = [f"""
CREATE TABLE IF NOT EXISTS scholarships (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  profile TEXT NOT NULL, key_org TEXT NOT NULL, key_name TEXT NOT NULL,
  {_text(OPPORTUNITY)},
  file_order INTEGER NOT NULL DEFAULT 0, imported_at TEXT NOT NULL DEFAULT '', source_file TEXT NOT NULL DEFAULT '',
  missing_from_latest_import INTEGER NOT NULL DEFAULT 0,
  UNIQUE (profile, key_org, key_name))
""", f"""
CREATE TABLE IF NOT EXISTS scholarship_cycles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scholarship_id INTEGER NOT NULL REFERENCES scholarships(id),
  year INTEGER NOT NULL,
  {_text(CYCLE)},
  missing_from_latest_import INTEGER NOT NULL DEFAULT 0,
  my_status TEXT NOT NULL DEFAULT 'not_started', my_notes TEXT NOT NULL DEFAULT '', submitted_at TEXT NOT NULL DEFAULT '',
  UNIQUE (scholarship_id, year))
"""]


class HeaderError(ValueError):
    """The file's header isn't COLUMNS in order. Nothing was written."""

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
    for table in SCHEMA:
        con.execute(table)
    return con


def _scratch(path):
    """For a dry run: an in-memory copy of the database. The file itself is opened read-only, so not even the
    new tables are added to it, and a missing file is never created."""
    mem = sqlite3.connect(":memory:")
    path = Path(path)
    if path.exists():
        src = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15)
        try:
            src.backup(mem)
        finally:
            src.close()
    mem.row_factory = sqlite3.Row
    for table in SCHEMA:
        mem.execute(table)
    return mem


def key_of(org, name):
    return (org or "").strip().casefold(), (name or "").strip().casefold()


# ---------- reading and checking a file ----------

def read_csv(path):
    """[(row number, [values])]. Row numbers count the header as row 1. Strips a BOM."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        lines = list(csv.reader(fh))
    if not lines:
        raise HeaderError([])
    header = [h.strip() for h in lines[0]]
    if header != COLUMNS:
        raise HeaderError(header)
    return [(i, vals) for i, vals in enumerate(lines[1:], start=2) if any(v.strip() for v in vals)]


def date_ok(v):
    if not DATE_RE.match(v or ""):
        return False
    try:
        date.fromisoformat(v)
        return True
    except ValueError:
        return False


def check_row(rec):
    """[(field, value, reason)] for every broken field; [] = the row is fine."""
    bad = []

    def no(field, reason):
        bad.append((field, rec[field], reason))

    for f in REQUIRED:
        if not rec[f]:
            no(f, "required, is empty")
    if not re.match(r"^20\d\d$", rec["cycle_year"]):
        no("cycle_year", "must be a year like 2027")
    if not rec["url"].startswith("https://"):
        no("url", "url must start with https://")
    if rec["source_url"] and not rec["source_url"].startswith("https://"):
        no("source_url", "url must start with https:// (or be blank)")
    amounts_ok = True
    for f in ("award_min", "award_max"):
        if rec[f] and not re.match(r"^[0-9]{1,9}$", rec[f]):
            no(f, "must be whole dollars, digits only (or blank)")
            amounts_ok = False
    if amounts_ok and rec["award_min"] and rec["award_max"] and int(rec["award_min"]) > int(rec["award_max"]):
        no("award_min", "is larger than award_max")
    for f, allowed in (("award_type", AWARD_TYPES), ("status", STATUSES), ("priority", PRIORITIES)):
        if rec[f] not in allowed:
            no(f, f"{f} must be one of: " + ", ".join(allowed))
    for f in ("renewable", "need_based"):
        if rec[f] not in YES_NO:
            no(f, "must be yes, no or blank")
    if rec["deadline"] not in DEADLINE_WORDS and not date_ok(rec["deadline"]):
        no("deadline", "date must be YYYY-MM-DD (a real date), rolling or Needs Verification")
    if rec["last_verified"] and not date_ok(rec["last_verified"]):
        no("last_verified", "date must be YYYY-MM-DD (or blank)")
    return bad


def parse(path):
    """(good records in file order, rejected [{row, field, value, reason}]). Raises HeaderError."""
    good, rejected, seen = [], [], {}
    for n, vals in read_csv(path):
        if len(vals) != len(COLUMNS):
            rejected.append({"row": n, "field": "", "value": "", "reason": f"has {len(vals)} columns, expected {len(COLUMNS)}"})
            continue
        rec = {c: v.strip() for c, v in zip(COLUMNS, vals)}
        bad = check_row(rec)
        if bad:
            rejected += [{"row": n, "field": f, "value": v, "reason": why} for f, v, why in bad]
            continue
        k = (*key_of(rec["organization"], rec["name"]), int(rec["cycle_year"]))
        if k in seen:
            rejected.append({"row": n, "field": "name", "value": rec["name"],
                             "reason": f"duplicate of row {seen[k]} for the same year, first one kept"})
            continue
        seen[k] = n
        rec["file_order"] = len(good)
        good.append(rec)
    return good, rejected


# ---------- import ----------

def import_file(db, profile, path, dry_run=False, now=None):
    """Import one CSV for one profile. Returns the summary dict. Raises HeaderError (nothing written).

    Counts are CSV rows (one opportunity in one year). dry_run: same checks and counts, nothing saved."""
    if not profile:
        raise ValueError("No profile given")
    good, rejected = parse(path)  # before touching the database: a bad header writes nothing
    stamp = now or datetime.now().isoformat(timespec="seconds")
    out = {"profile": profile, "file": Path(path).name, "dry_run": bool(dry_run), "inserted": 0, "updated": 0,
           "unchanged": 0, "new_scholarships": 0, "rejected": rejected, "missing": []}
    groups = {}  # opportunity -> its rows, in the order first seen
    for rec in good:
        groups.setdefault(key_of(rec["organization"], rec["name"]), []).append(rec)
    years = {int(r["cycle_year"]) for r in good}
    with LOCK:
        con = _scratch(db) if dry_run else connect(db)
        try:
            con.execute("BEGIN IMMEDIATE")
            have = {(r["key_org"], r["key_name"]): r for r in
                    con.execute("SELECT * FROM scholarships WHERE profile=?", (profile,))}
            in_file = set()  # (scholarship id, year)
            for k, recs in groups.items():
                head = max(recs, key=lambda r: int(r["cycle_year"]))
                vals = [head[c] for c in OPPORTUNITY]
                old = have.get(k)
                changed = False
                if old is None:
                    sid = con.execute(
                        f"INSERT INTO scholarships (profile, key_org, key_name, {', '.join(OPPORTUNITY)}, file_order, "
                        f"imported_at, source_file) VALUES ({', '.join('?' * (len(OPPORTUNITY) + 6))})",
                        [profile, *k, *vals, head["file_order"], stamp, out["file"]]).lastrowid
                    out["new_scholarships"] += 1
                else:
                    sid = old["id"]
                    changed = [old[c] for c in OPPORTUNITY] != vals or old["file_order"] != head["file_order"] \
                        or bool(old["missing_from_latest_import"])
                    if changed:
                        con.execute(f"UPDATE scholarships SET {', '.join(c + '=?' for c in OPPORTUNITY)}, file_order=?, "
                                    "imported_at=?, source_file=?, missing_from_latest_import=0 WHERE id=?",
                                    vals + [head["file_order"], stamp, out["file"], sid])
                for rec in recs:
                    year = int(rec["cycle_year"])
                    in_file.add((sid, year))
                    cvals = [rec[c] for c in CYCLE]
                    cyc = con.execute("SELECT * FROM scholarship_cycles WHERE scholarship_id=? AND year=?", (sid, year)).fetchone()
                    if cyc is None:  # a new year starts with the person's fields blank; older years keep theirs
                        con.execute(f"INSERT INTO scholarship_cycles (scholarship_id, year, {', '.join(CYCLE)}) "
                                    f"VALUES ({', '.join('?' * (len(CYCLE) + 2))})", [sid, year, *cvals])
                        out["inserted"] += 1
                    elif changed or [cyc[c] for c in CYCLE] != cvals or cyc["missing_from_latest_import"]:
                        con.execute(f"UPDATE scholarship_cycles SET {', '.join(c + '=?' for c in CYCLE)}, "
                                    "missing_from_latest_import=0 WHERE id=?", cvals + [cyc["id"]])
                        out["updated"] += 1
                    else:
                        out["unchanged"] += 1
            # Never deleted. An opportunity the file doesn't name is flagged. So is a year of one, but only for
            # years the file covers: a file of next year's rows says nothing about earlier years.
            for k, old in have.items():
                if k not in groups and old["source_file"].startswith("discovery:"):
                    continue  # accepted from discovery (scholarship_discovery.py), never part of a CSV
                gone = k not in groups
                if gone:
                    con.execute("UPDATE scholarships SET missing_from_latest_import=1 WHERE id=?", (old["id"],))
                    out["missing"].append({"organization": old["organization"], "name": old["name"], "year": None})
                for cyc in con.execute("SELECT * FROM scholarship_cycles WHERE scholarship_id=?", (old["id"],)).fetchall():
                    if cyc["year"] in years and (old["id"], cyc["year"]) not in in_file:
                        con.execute("UPDATE scholarship_cycles SET missing_from_latest_import=1 WHERE id=?", (cyc["id"],))
                        if not gone:
                            out["missing"].append({"organization": old["organization"], "name": old["name"], "year": cyc["year"]})
            if dry_run:
                con.rollback()
            else:
                con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()
    out["flagged_missing"] = len(out["missing"])
    out["rejected_rows"] = len({r["row"] for r in rejected})
    out["ok"] = not rejected
    return out


def summary_text(out):
    """Counts and the rejected rows. Never prints notes or eligibility text."""
    lines = [("DRY RUN, nothing saved. " if out["dry_run"] else "") +
             f"{out['file']} for {out['profile']}: {out['inserted']} inserted, {out['updated']} updated, "
             f"{out['unchanged']} unchanged, {out['rejected_rows']} rejected, {out['flagged_missing']} flagged missing "
             f"({out['new_scholarships']} new scholarships)"]
    for r in out["rejected"]:
        lines.append(f"  row {r['row']}: {r['field'] or '(row)'} = {r['value']!r}: {r['reason']}")
    for m in out["missing"]:
        year = f" ({m['year']})" if m["year"] else ""
        lines.append(f"  not in this file any more (kept, flagged): {m['organization']} / {m['name']}{year}")
    return "\n".join(lines)


# ---------- reading, editing, export ----------

def _cycle(r):
    out = {"id": r["id"], "year": r["year"], **{c: r[c] for c in CYCLE + MINE}}
    out["missing_from_latest_import"] = bool(r["missing_from_latest_import"])
    return out


def list_rows(db, profile):
    """One dict per opportunity, in the CSV's order, each with its "cycles", newest year first."""
    if not Path(db).exists():
        return []
    con = connect(db)
    try:
        rows = []
        for s in con.execute("SELECT * FROM scholarships WHERE profile=? ORDER BY file_order, id", (profile,)).fetchall():
            row = {c: s[c] for c in ["id", *OPPORTUNITY, "file_order", "imported_at", "source_file"]}
            row["missing_from_latest_import"] = bool(s["missing_from_latest_import"])
            row["cycles"] = [_cycle(c) for c in con.execute(
                "SELECT * FROM scholarship_cycles WHERE scholarship_id=? ORDER BY year DESC", (s["id"],))]
            rows.append(row)
    finally:
        con.close()
    return rows


def annotate(db, profile, cycle_id, my_status=None, my_notes=None, submitted_at=None):
    """Change only the person's own fields on one year. Returns that cycle."""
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
        if submitted_at and not date_ok(submitted_at):
            raise ValueError("Submitted date must be YYYY-MM-DD")
        sets.append("submitted_at=?"), args.append(submitted_at)
    if not sets:
        raise ValueError("Nothing to change")
    if not Path(db).exists():
        raise KeyError("No such scholarship")
    with LOCK:
        con = connect(db)
        try:
            cur = con.execute(f"UPDATE scholarship_cycles SET {', '.join(sets)} WHERE id=? AND scholarship_id IN "
                              "(SELECT id FROM scholarships WHERE profile=?)", args + [int(cycle_id), profile])
            if not cur.rowcount:
                raise KeyError("No such scholarship")
            con.commit()
            r = con.execute("SELECT * FROM scholarship_cycles WHERE id=?", (int(cycle_id),)).fetchone()
        finally:
            con.close()
    return _cycle(r)


def export_file(db, profile, path, with_mine=False):
    """Write a new CSV and return how many rows. Never overwrites a file.

    Plain: the import header, only what the latest import still holds, so it can be imported again.
    with_mine: everything, plus the person's own columns and the missing flag (a copy to read or keep;
    the importer refuses that header)."""
    header = COLUMNS + (MINE + ["missing_from_latest_import"] if with_mine else [])
    lines = []
    for s in list_rows(db, profile):
        for c in sorted(s["cycles"], key=lambda c: c["year"]):
            gone = s["missing_from_latest_import"] or c["missing_from_latest_import"]
            if gone and not with_mine:
                continue
            rec = {**s, **c, "cycle_year": c["year"], "missing_from_latest_import": "yes" if gone else ""}
            lines.append([rec[k] for k in header])
    with open(path, "x", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(lines)
    return len(lines)


# ---------- web app routes (webext.ROUTES) ----------

def _files(web, name):
    d = Path(web.folder(name)) / "scholarships"
    return sorted(p.name for p in d.glob("*.csv")) if d.is_dir() else []


def handle_list(web, name, args):
    web.folder(name)  # KeyError for an unknown person
    return {"rows": list_rows(db_path(web.DATA_ROOT), name), "files": _files(web, name),
            "folder": "scholarships/" if name == web.ROOT_NAME else f"profiles/{name}/scholarships/",
            "award_types": AWARD_TYPES, "statuses": STATUSES, "priorities": PRIORITIES, "my_statuses": MY_STATUSES}


def handle_annotate(web, name, body):
    web.folder(name)
    fields = {k: body[k] for k in MINE if k in body}
    try:
        cycle_id = int(body["cycle_id"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("Bad scholarship id")
    return {"cycle": annotate(db_path(web.DATA_ROOT), name, cycle_id, **fields)}


def handle_import(web, name, body):
    """Re-import one CSV from the person's scholarships/ folder (named, never a path)."""
    files = _files(web, name)
    f = body.get("file")
    if f not in files:
        raise ValueError("Pick a .csv file from the scholarships folder")
    try:
        out = import_file(db_path(web.DATA_ROOT), name, Path(web.folder(name)) / "scholarships" / f)
    except HeaderError as e:
        raise ValueError(str(e))
    return {"summary": out, "text": summary_text(out)}

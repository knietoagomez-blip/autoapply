"""Copy applicant data from a source-checkout HandsOff folder into release data."""
import http.client
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
from pathlib import Path
from urllib.parse import quote

import yaml
import profile_layout


STATE_FILE = ".migration-state.json"
FIXED_FILES = ("profile.yaml", "secrets.env", "tracker.csv", "accounts.json", "firms.yaml",
               "status_history.json", "run.log")
EMAIL_FILES = ("email_oauth.json", "email_suggestions.json", "email_events.json")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,30}\Z")
DOC_PATTERNS = ("resume*", "transcript*", "cover*", "cover-letter*", "cover_letter*")
PROGRAMS_SCHEMA = """
CREATE TABLE IF NOT EXISTS programs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  profile TEXT NOT NULL, kind TEXT NOT NULL, key_org TEXT NOT NULL, key_name TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '', organization TEXT NOT NULL DEFAULT '', type TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '', application_platform TEXT NOT NULL DEFAULT '', deadline TEXT NOT NULL DEFAULT '',
  eligibility TEXT NOT NULL DEFAULT '', paid TEXT NOT NULL DEFAULT '', hours_per_week TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '', source_url TEXT NOT NULL DEFAULT '',
  priority TEXT NOT NULL DEFAULT '', file_order INTEGER NOT NULL DEFAULT 0, imported_at TEXT NOT NULL DEFAULT '',
  source_file TEXT NOT NULL DEFAULT '', missing_from_latest_import INTEGER NOT NULL DEFAULT 0,
  my_status TEXT NOT NULL DEFAULT 'not_started', my_notes TEXT NOT NULL DEFAULT '', submitted_at TEXT NOT NULL DEFAULT '',
  UNIQUE (profile, kind, key_org, key_name))
"""
# The two Scholarships tables, kept here so migration doesn't import that feature.
# They must match scholarships.SCHEMA (test_migrate.py compares them).
SCHOLARSHIPS_SCHEMA = ("""
CREATE TABLE IF NOT EXISTS scholarships (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  profile TEXT NOT NULL, key_org TEXT NOT NULL, key_name TEXT NOT NULL,
  organization TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL DEFAULT '', award_min TEXT NOT NULL DEFAULT '', award_max TEXT NOT NULL DEFAULT '',
  award_type TEXT NOT NULL DEFAULT '', renewable TEXT NOT NULL DEFAULT '', need_based TEXT NOT NULL DEFAULT '',
  recommendations TEXT NOT NULL DEFAULT '', eligibility TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  file_order INTEGER NOT NULL DEFAULT 0, imported_at TEXT NOT NULL DEFAULT '', source_file TEXT NOT NULL DEFAULT '',
  missing_from_latest_import INTEGER NOT NULL DEFAULT 0,
  UNIQUE (profile, key_org, key_name))
""", """
CREATE TABLE IF NOT EXISTS scholarship_cycles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scholarship_id INTEGER NOT NULL REFERENCES scholarships(id),
  year INTEGER NOT NULL,
  deadline TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '', priority TEXT NOT NULL DEFAULT '',
  last_verified TEXT NOT NULL DEFAULT '', missing_from_latest_import INTEGER NOT NULL DEFAULT 0,
  my_status TEXT NOT NULL DEFAULT 'not_started', my_notes TEXT NOT NULL DEFAULT '', submitted_at TEXT NOT NULL DEFAULT '',
  UNIQUE (scholarship_id, year))
""")
DB_TABLES = ("programs", "scholarships")  # the tables of data/programs.db that name a person


def _release():
    return os.environ.get("HANDSOFF_RELEASE_MODE") == "1"


def _safe_source(value):
    try:
        p = Path(os.path.expanduser(str(value or ""))).resolve(strict=True)
    except (OSError, RuntimeError, TypeError):
        raise ValueError("Choose an existing HandsOff folder.")
    if not p.is_dir():
        raise ValueError("Choose an existing HandsOff folder.")
    return p


def _inside(path, root):
    try:
        Path(path).resolve(strict=True).relative_to(Path(root).resolve(strict=True))
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def _profile_info(path, folder_name, is_root=False, source_root=None):
    p = path / "profile.yaml"
    if not p.is_file() or p.is_symlink():
        return None
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    first = str(data.get("first_name") or "").strip()
    target_source = (first if is_root else folder_name)
    target = (re.sub(r"[^a-z0-9_-]+", "-", target_source.lower()).strip("-_")[:31] or "")
    count, total = _inventory(path, data, source_root)
    return {"name": folder_name, "first_name": first, "suggested_name": target, "root_layout": bool(is_root),
            "exists": False, "file_count": count, "size": total,
            "tracker_mtime_ns": _mtime(path / "tracker.csv")}


def _mtime(path):
    try:
        return path.stat().st_mtime_ns if path.is_file() else None
    except OSError:
        return None


def _inventory(person_dir, prof, source_root=None):
    paths = set()
    for f in FIXED_FILES + EMAIL_FILES:
        p = person_dir / f
        if p.is_file() and not p.is_symlink():
            paths.add(p)
    paths.update(p for pattern in DOC_PATTERNS for p in person_dir.glob(pattern)
                 if p.is_file() and not p.is_symlink())
    browser = person_dir / "browser-profile"
    if browser.is_dir() and not browser.is_symlink():
        for base, dirs, names in os.walk(browser, followlinks=False):
            dirs[:] = [d for d in dirs if not (Path(base) / d).is_symlink()]
            paths.update(Path(base) / f for f in names if not (Path(base) / f).is_symlink())
    for key in ("resume_path", "transcript_path", "cover_letter_path"):
        value = prof.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        original = Path(os.path.expanduser(value.strip()))
        possible = [original] if original.is_absolute() else [person_dir / original]
        if not original.is_absolute() and source_root is not None:
            possible.append(Path(source_root) / original)
        for candidate in possible:
            try:
                p = candidate.resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if p.is_file() and not p.is_symlink():
                paths.add(p)
                break
    safe = sorted(paths, key=lambda p: str(p))
    return len(safe), sum(p.stat().st_size for p in safe)


def _columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def _db_people(path, person_name, is_root=False):
    """The names under which this person has rows in the old data/programs.db."""
    db = path / "data" / "programs.db"
    if not db.is_file() or db.is_symlink():
        return []
    candidates = [person_name]
    if is_root:
        candidates += ["_root", "root", ""]
    try:
        con = sqlite3.connect(f"file:{quote(str(db), safe='/')}?mode=ro", uri=True, timeout=2)
        try:
            have = set()
            for table in DB_TABLES:
                if "profile" in _columns(con, table):  # an older database may hold only one of them, or neither
                    have |= {r[0] for r in con.execute(f"SELECT DISTINCT profile FROM {table}")}
            return [x for x in dict.fromkeys(candidates) if x in have]
        finally:
            con.close()
    except sqlite3.Error:
        raise ValueError("The old HandsOff programs or scholarships data could not be read. Close it and try again.")


def _load_state(web):
    try:
        val = json.loads((Path(web.DATA_ROOT) / STATE_FILE).read_text(encoding="utf-8"))
        return val if isinstance(val, list) else []
    except (OSError, ValueError):
        return []


def _save_state(web, values):
    data = Path(web.DATA_ROOT)
    data.mkdir(parents=True, exist_ok=True)
    p = data / (STATE_FILE + ".tmp")
    p.write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(p, 0o600)
    p.replace(data / STATE_FILE)
    os.chmod(data / STATE_FILE, 0o600)


def _roots(web, extra=None):
    home = Path.home()
    roots = [home / "Desktop" / "autoapply", home / "autoapply"]
    if extra:
        roots.append(_safe_source(extra))
    roots.extend(Path(s["source"]) for s in _load_state(web) if isinstance(s, dict) and s.get("source"))
    out = []
    own = {Path(web.ROOT).resolve(), Path(web.DATA_ROOT).resolve()}
    for p in roots:
        try:
            p = p.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if p.is_dir() and p not in own and p not in out:
            out.append(p)
    return out


def _find_people(root, web):
    found = []
    profiles = root / "profiles"
    if profiles.is_dir() and not profiles.is_symlink():
        for d in sorted(profiles.iterdir(), key=lambda p: p.name.casefold()):
            if d.is_dir() and not d.is_symlink():
                item = _profile_info(d, d.name, source_root=root)
                if item:
                    found.append(item)
    include_root = bool(getattr(web, "INCLUDE_ROOT_SOURCE", False))
    if (not found or include_root) and ((root / "profile.yaml").is_file() or (root / "tracker.csv").is_file()):
        item = _profile_info(root, "_root", True, source_root=root)
        if item:
            found.append(item)
    existing = set()
    try:
        existing = {p.name.casefold() for p in (Path(web.DATA_ROOT) / "profiles").iterdir() if p.is_dir()}
    except OSError:
        pass
    state = _load_state(web)
    for item in found:
        suggested = item["suggested_name"]
        item["exists"] = bool(suggested and suggested.casefold() in existing)
        prior = next((s for s in state if s.get("source") == str(root) and s.get("person") == item["name"]), None)
        item["copied"] = bool(prior)
        item["newer"] = bool(prior and item["tracker_mtime_ns"] is not None and
                              item["tracker_mtime_ns"] > prior.get("tracker_mtime_ns", 0))
        item["program_profiles"] = _db_people(root, item["name"], item["root_layout"])
    return found


def find_old(web, extra=None):
    """Return migration candidates without reading or returning sensitive values."""
    if not _release():
        return []
    found = []
    for root in _roots(web, extra):
        people = _find_people(root, web)
        if people:
            found.append({"source": str(root), "label": _source_label(root), "people": people})
    return found


def _source_label(root):
    home = Path.home()
    try:
        return str(root.relative_to(home)) or "Home"
    except ValueError:
        return str(root)


def _live_pid(path):
    try:
        pid = int(path.read_text(encoding="ascii").split()[0])
    except (OSError, ValueError, IndexError, UnicodeError):
        return False
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def _old_app_running():
    conn = http.client.HTTPConnection("127.0.0.1", 8765, timeout=1.0)
    try:
        conn.request("GET", "/api/ping", headers={"Host": "127.0.0.1:8765"})
        response = conn.getresponse()
        body = json.loads(response.read(2048).decode("utf-8")) if response.status == 200 else {}
        return (isinstance(body, dict) and body.get("app") == "HandsOff" and
                not (body.get("release") is True and
                     str(Path(body.get("data") or "").expanduser().resolve()) == str(Path(os.environ.get("HANDSOFF_DATA_DIR", "")).expanduser().resolve())))
    except (OSError, ValueError, http.client.HTTPException, UnicodeError):
        return False
    finally:
        conn.close()


def _validate_name(value):
    name = str(value or "").strip().lower()
    if not NAME_RE.fullmatch(name) or name == "all":
        raise ValueError("Choose a short profile name using letters, numbers, hyphens or underscores.")
    return name


def _copy_one(source_person, target, prof, source_root=None):
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.chmod(target, 0o700)
    allowed = set(FIXED_FILES + EMAIL_FILES + ("browser-profile",))
    allowed.update(str(p.relative_to(source_person)) for pattern in DOC_PATTERNS
                   for p in source_person.glob(pattern) if p.is_file() and not p.is_symlink())
    external_files, changed_paths = [], {}
    for key in ("resume_path", "transcript_path", "cover_letter_path"):
        value = prof.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        original = Path(os.path.expanduser(value.strip()))
        possible = [original] if original.is_absolute() else [source_person / original]
        if not original.is_absolute() and source_root is not None:
            possible.append(Path(source_root) / original)
        p = None
        for candidate in possible:
            try:
                p = candidate.resolve(strict=True)
                break
            except (OSError, RuntimeError):
                continue
        if p is None:
            continue
        if not p.is_file() or p.is_symlink():
            continue
        if _inside(p, source_person):
            rel = str(p.relative_to(source_person))
            allowed.add(rel)
            if original.is_absolute():
                changed_paths[key] = rel
        else:
            stem = key.removesuffix("_path")
            rel = stem + p.suffix
            if (source_person / rel).exists() or (target / rel).exists() or any(old_rel == rel for _, old_rel in external_files):
                rel = stem + "-imported" + p.suffix
                serial = 2
                while ((source_person / rel).exists() or (target / rel).exists() or
                       any(old_rel == rel for _, old_rel in external_files)):
                    rel = f"{stem}-imported-{serial}{p.suffix}"
                    serial += 1
            external_files.append((p, rel))
            changed_paths[key] = rel
    for rel in sorted(allowed):
        src = source_person / rel
        if not src.exists():
            continue
        if src.is_symlink() or not _inside(src, source_person):
            raise ValueError("This folder contains a linked file. Remove the link before copying it.")
        if src.is_dir() and rel != "browser-profile":
            raise ValueError("The old profile has an unexpected folder where a file should be.")
        dst = target / rel
        if src.is_dir():
            for base, dirs, files in os.walk(src, followlinks=False):
                b = Path(base)
                if any((b / d).is_symlink() for d in dirs) or any((b / f).is_symlink() for f in files):
                    raise ValueError("This folder contains a linked file. Remove the link before copying it.")
                destbase = target / b.relative_to(source_person)
                destbase.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.chmod(destbase, 0o700)
                for directory in dirs:
                    (destbase / directory).mkdir(mode=0o700, exist_ok=True)
                    os.chmod(destbase / directory, 0o700)
                for filename in files:
                    shutil.copy2(b / filename, destbase / filename, follow_symlinks=False)
        elif src.is_file():
            dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copy2(src, dst, follow_symlinks=False)
            if rel == "secrets.env":
                os.chmod(dst, 0o600)
    for src, rel in external_files:
        dst = target / rel
        if dst.exists():
            raise ValueError("Two profile documents have the same destination name. Rename one before copying.")
        shutil.copy2(src, dst, follow_symlinks=False)
    if changed_paths:
        profile_file = target / "profile.yaml"
        copied_profile = dict(prof)
        copied_profile.update(changed_paths)
        profile_file.write_text(yaml.safe_dump(copied_profile, sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.chmod(profile_file, stat.S_IMODE((source_person / "profile.yaml").stat().st_mode))
    return target


def _insert(con, table, values):
    names = ",".join('"' + c.replace('"', '""') + '"' for c in values)
    return con.execute(f"INSERT INTO {table} ({names}) VALUES ({','.join('?' for _ in values)})",
                       list(values.values())).lastrowid


def _rows(con, table, where, value):
    return [dict(r) for r in con.execute(f"SELECT * FROM {table} WHERE {where}=? ORDER BY id", (value,))]


def _copy_programs(src, dst, mappings):
    n = 0
    for old_name, new_name in mappings:
        for row in _rows(src, "programs", "profile", old_name):
            del row["id"]
            row["profile"] = new_name
            # Existing target records are never overwritten.
            keys = (new_name, row["kind"], row["key_org"], row["key_name"])
            if dst.execute("SELECT 1 FROM programs WHERE profile=? AND kind=? AND key_org=? AND key_name=?", keys).fetchone():
                raise ValueError(f"Programs data already exists for {new_name}. Choose a different profile name.")
            _insert(dst, "programs", row)
            n += 1
    return n


def _copy_scholarships(src, dst, mappings, with_cycles):
    """Each scholarship gets a new id here, and its years are re-pointed at it. The person's own
    my_status / my_notes / submitted_at come across as they are."""
    n = years = 0
    for old_name, new_name in mappings:
        for row in _rows(src, "scholarships", "profile", old_name):
            old_id = row.pop("id")
            row["profile"] = new_name
            keys = (new_name, row["key_org"], row["key_name"])
            if dst.execute("SELECT 1 FROM scholarships WHERE profile=? AND key_org=? AND key_name=?", keys).fetchone():
                raise ValueError(f"Scholarships data already exists for {new_name}. Choose a different profile name.")
            new_id = _insert(dst, "scholarships", row)
            n += 1
            for cycle in _rows(src, "scholarship_cycles", "scholarship_id", old_id) if with_cycles else []:
                del cycle["id"]
                cycle["scholarship_id"] = new_id
                _insert(dst, "scholarship_cycles", cycle)
                years += 1
    return n, years


def _copy_db(source_root, web, mappings):
    """Copy the chosen people's programs and scholarships, all in one transaction. Returns the row counts."""
    counts = {"programs": 0, "scholarships": 0, "scholarship_cycles": 0}
    src_db = source_root / "data" / "programs.db"
    if not src_db.is_file() or src_db.is_symlink() or not mappings:
        return counts
    src = dst = None
    try:
        src = sqlite3.connect(f"file:{quote(str(src_db), safe='/')}?mode=ro", uri=True, timeout=5)
        src.row_factory = sqlite3.Row
        programs_there = "profile" in _columns(src, "programs")
        scholarships_there = "profile" in _columns(src, "scholarships")
        if not (programs_there or scholarships_there):
            return counts
        target_db = Path(web.DATA_ROOT) / "data" / "programs.db"
        target_db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        dst = sqlite3.connect(str(target_db), timeout=10)
        dst.execute("PRAGMA busy_timeout=10000")
        dst.execute("BEGIN IMMEDIATE")  # first, so a rollback also takes back any table made here
        if programs_there:
            dst.execute(PROGRAMS_SCHEMA)
            counts["programs"] = _copy_programs(src, dst, mappings)
        if scholarships_there:
            for table in SCHOLARSHIPS_SCHEMA:
                dst.execute(table)
            with_cycles = "scholarship_id" in _columns(src, "scholarship_cycles")
            counts["scholarships"], counts["scholarship_cycles"] = _copy_scholarships(src, dst, mappings, with_cycles)
        os.chmod(target_db, 0o600)
        dst.commit()
    except sqlite3.Error:
        if dst is not None:
            dst.rollback()
        raise ValueError("The programs and scholarships data could not be copied. Nothing was imported. "
                         "Close the old HandsOff and try again.")
    except BaseException:
        if dst is not None:
            dst.rollback()
        raise
    finally:
        for con in (src, dst):
            if con is not None:
                con.close()
    return counts


def handle_get(web, name, args):
    extra = (args.get("source") or [None])[0] if isinstance(args, dict) else None
    return {"enabled": _release(), "sources": find_old(web, extra)}


def handle_post(web, name, body):
    cli = bool(getattr(web, "CLI", False))
    if not _release() and not cli:
        raise ValueError("Import is available in the HandsOff beta app only.")
    if not isinstance(body, dict):
        raise ValueError("Choose a source folder and at least one profile to copy.")
    if not body.get("source"):
        raise ValueError("Choose a source folder shown by HandsOff.")
    source = _safe_source(body.get("source"))
    # Only known candidate roots or the explicit path in this request may be used.
    roots = _roots(web, str(source))
    current_source = cli and source == Path(web.DATA_ROOT).resolve()
    if source not in roots and not current_source:
        raise ValueError("Choose a source folder shown by HandsOff.")
    selected = body.get("people")
    if not isinstance(selected, list) or not selected:
        raise ValueError("Choose at least one profile to copy.")
    candidates = {p["name"]: p for p in _find_people(source, web)}
    locks = [source / "profiles" / p / ".run.lock" for p in candidates]
    if any(_live_pid(p) for p in locks) or _live_pid(source / ".run.lock"):
        raise ValueError("Close the old HandsOff first, then try copying again.")
    with web.LOCK:
        if _old_app_running():
            raise ValueError("Close the old HandsOff first, then try copying again.")
        all_names = set(getattr(web, "RUNS", {}).keys())
        all_names.update(web.people())
        for person_name in all_names:
            web.check_idle(person_name)
            terminal_run = getattr(web, "terminal_run", None)
            if terminal_run and terminal_run(person_name):
                raise ValueError("A HandsOff run is going. Wait for it to finish before copying data.")
        existing = {p.name.casefold() for p in (Path(web.DATA_ROOT) / "profiles").iterdir() if p.is_dir()} if (Path(web.DATA_ROOT) / "profiles").exists() else set()
        todo, seen, mappings = [], set(), []
        for raw in selected:
            if not isinstance(raw, dict):
                raise ValueError("Choose profiles from the list.")
            old_name = str(raw.get("name") or "")
            if old_name in seen or old_name not in candidates:
                raise ValueError("Choose profiles from the list.")
            seen.add(old_name)
            item = candidates[old_name]
            default = item["suggested_name"]
            new_name = _validate_name(raw.get("new_name") or default)
            if new_name.casefold() in existing:
                raise ValueError(f"A profile named {new_name} already exists. Choose a different name.")
            existing.add(new_name.casefold())
            person_dir = source if item["root_layout"] else source / "profiles" / old_name
            if not (person_dir / "profile.yaml").is_file():
                raise ValueError("The selected profile is no longer available.")
            profile = yaml.safe_load((person_dir / "profile.yaml").read_text(encoding="utf-8")) or {}
            if not isinstance(profile, dict):
                profile = {}
            todo.append((old_name, new_name, person_dir, profile, item))
            for db_profile in item["program_profiles"]:
                mappings.append((db_profile, new_name))
        target_root = Path(web.DATA_ROOT) / "profiles"
        target_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(target_root, 0o700)
        staging, committed, state = [], [], _load_state(web)
        old_state = list(state)
        state_path = Path(web.DATA_ROOT) / STATE_FILE
        had_state = state_path.exists()
        try:
            for old_name, new_name, person_dir, profile, item in todo:
                dest = target_root / new_name
                if dest.exists():
                    raise ValueError(f"A profile named {new_name} already exists. Choose a different name.")
                tmp = target_root / (".migrate-" + new_name + "." + str(os.getpid()))
                if tmp.exists():
                    shutil.rmtree(tmp)
                _copy_one(person_dir, tmp, profile, source)
                staging.append((tmp, dest))
                state.append({"source": str(source), "person": old_name, "target": new_name,
                              "tracker_mtime_ns": item["tracker_mtime_ns"] or 0})
            for tmp, dest in staging:
                os.rename(tmp, dest)
                committed.append(dest)
            _save_state(web, state)
            copied = _copy_db(source, web, mappings)  # last: if it fails, the folders are removed again
        except BaseException:
            for tmp, _ in staging:
                if tmp.exists():
                    shutil.rmtree(tmp, ignore_errors=True)
            for dest in committed:
                shutil.rmtree(dest, ignore_errors=True)
            try:
                if had_state:
                    _save_state(web, old_state)
                elif state_path.exists():
                    state_path.unlink()
            except OSError:
                pass
            raise
    return {"copied": [new for _, new, *_ in todo], "program_rows": copied["programs"],
            "scholarship_rows": copied["scholarships"], "scholarship_cycle_rows": copied["scholarship_cycles"],
            "source_untouched": True, "message": "The old folder is untouched. You can delete it by hand later."}


def main(argv=None):
    """Copy the old root-layout profile into profiles/NAME without importing web.py or paths.py."""
    import argparse
    import threading
    from types import SimpleNamespace

    ap = argparse.ArgumentParser(description="Copy old root profile files into a named HandsOff profile.")
    ap.add_argument("--name", required=True, help="new profile folder name")
    args = ap.parse_args(argv)
    try:
        name = _validate_name(args.name)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    data_root = Path(os.environ.get("HANDSOFF_DATA_DIR", Path(__file__).resolve().parent)).expanduser().resolve()
    if not profile_layout.root_layout_present(data_root):
        print("No old root profile or tracker was found in this HandsOff data folder.", file=sys.stderr)
        return 2
    if not (data_root / "profile.yaml").is_file():
        print("The root tracker has no profile.yaml to migrate. Restore it or create a new profile.", file=sys.stderr)
        return 2

    web = SimpleNamespace(
        CLI=True, INCLUDE_ROOT_SOURCE=True, DATA_ROOT=data_root, ROOT=Path(__file__).resolve().parent,
        ROOT_NAME="_root", LOCK=threading.Lock(), RUNS={},
        people=lambda: profile_layout.profiles(data_root),
        check_idle=lambda person_name: None,
    )
    try:
        result = handle_post(web, "", {"source": str(data_root),
                                        "people": [{"name": "_root", "new_name": name}]})
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"Copied the old root data into profiles/{name}/. Root profile and tracker files remain in place; "
          "existing Programs and Scholarships records were preserved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

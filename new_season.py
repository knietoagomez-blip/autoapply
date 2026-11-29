"""Preview or start a new recruiting season for one profile."""
import argparse
import csv
import io
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

import csvstore

ROOT = Path(__file__).resolve().parent
DATA_ROOT = Path(os.environ.get("HANDSOFF_DATA_DIR", ROOT)).expanduser().resolve()
PROFILES = DATA_ROOT / "profiles"


def _search_block(text):
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if re.match(r"^search\s*:", line)), None)
    if start is None:
        raise ValueError("firms.yaml has no search section.")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^[^\s#][^\n]*:", lines[i])), len(lines))
    return lines, start, end


def update_firms_text(text, year):
    """Change season fields while retaining comments and unrelated YAML text."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        raise ValueError("firms.yaml is not valid YAML.") from None
    if not isinstance(data, dict):
        raise ValueError("firms.yaml must contain a mapping.")
    search = data.get("search") or {}
    if not isinstance(search, dict):
        raise ValueError("firms.yaml search settings must be a mapping.")
    old_year = search.get("year")
    try:
        old_year = int(old_year)
    except (TypeError, ValueError):
        old_year = year - 1
    lines, start, end = _search_block(text)

    year_line = next((i for i in range(start + 1, end) if re.match(r"^\s{2}year\s*:", lines[i])), None)
    if year_line is None:
        lines.insert(start + 1, f'  year: "{year}"  # recruiting season\n')
        end += 1
    else:
        lines[year_line] = re.sub(r"^(\s{2}year\s*:\s*)(?:['\"])?\d{4}(?:['\"])?", rf'\g<1>"{year}"', lines[year_line])

    # Replace the old year only inside search_queries. Keep list formatting and comments.
    sq = next((i for i in range(start + 1, end) if re.match(r"^\s{2}search_queries\s*:", lines[i])), None)
    if sq is not None:
        qend = next((i for i in range(sq + 1, end) if re.match(r"^\s{2}[A-Za-z_][\w-]*\s*:", lines[i])), end)
        for i in range(sq + 1, qend):
            lines[i] = re.sub(rf"(?<!\d){old_year}(?!\d)", str(year), lines[i])

    elig = next((i for i in range(start + 1, end) if re.match(r"^\s{2}eligibility\s*:", lines[i])), None)
    if elig is None:
        if end > start + 1 and not lines[end - 1].endswith("\n"):
            lines[end - 1] += "\n"
        lines[end:end] = ["  eligibility:\n", f"    internship_years: [{year}]\n"]
    else:
        eend = next((i for i in range(elig + 1, end) if re.match(r"^\s{2}[A-Za-z_][\w-]*\s*:", lines[i])), end)
        target = next((i for i in range(elig + 1, eend) if re.match(r"^\s{4}internship_years\s*:", lines[i])), None)
        if target is not None:
            prefix = re.match(r"^(\s{4}internship_years\s*:\s*)", lines[target]).group(1)
            values = (data.get("search", {}).get("eligibility") or {}).get("internship_years", [])
            if not isinstance(values, list):
                values = []
            years = list(dict.fromkeys([int(v) for v in values if str(v).isdigit()] + [year]))
            comment = re.search(r"\s+#.*$", lines[target].rstrip("\n"))
            lines[target] = prefix + "[" + ", ".join(map(str, years)) + "]" + (comment.group(0) if comment else "") + "\n"
        else:
            lines[eend:eend] = [f"    internship_years: [{year}]\n"]

    result = "".join(lines)
    try:
        yaml.safe_load(result)  # validate the edited document before it can be saved
    except yaml.YAMLError:
        raise ValueError("Updating firms.yaml would make it invalid YAML.") from None
    return result, old_year


def _atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _tracker_header(path):
    if Path(path).exists():
        with Path(path).open(newline="", encoding="utf-8-sig") as f:
            return next(csv.reader(f), None) or list(csvstore.COLS)
    return list(csvstore.COLS)


def _empty_tracker_bytes(path):
    out = io.StringIO(newline="")
    csv.writer(out).writerow(_tracker_header(path))
    return out.getvalue().encode("utf-8")


def preview(profile_dir, firms_path, year, shared=False):
    try:
        year = int(year)
    except (TypeError, ValueError):
        raise ValueError("Year must be a four-digit year.") from None
    if year < 2000 or year > 2100:
        raise ValueError("Year must be between 2000 and 2100.")
    profile_dir, firms_path = Path(profile_dir), Path(firms_path)
    if not firms_path.is_file():
        raise ValueError("Search settings file is missing.")
    text = firms_path.read_text(encoding="utf-8")
    updated, old_year = update_firms_text(text, year)
    if year <= old_year:
        raise ValueError(f"New year must be after the current recruiting year ({old_year}).")
    tracker = profile_dir / "tracker.csv"
    archive = profile_dir / f"tracker.season-{old_year}.csv"
    firms_backup = firms_path.with_name(f"{firms_path.name}.season-{old_year}.bak")
    if archive.exists() and tracker.exists():
        raise ValueError(f"Season archive already exists: {archive.name}")
    if firms_backup.exists():
        raise ValueError(f"Search settings backup already exists: {firms_backup.name}")
    rows = 0
    if tracker.exists():
        with tracker.open(newline="", encoding="utf-8-sig") as f:
            rows = max(0, sum(1 for _ in csv.reader(f)) - 1)
    return {"year": year, "old_year": old_year, "rows": rows, "shared": bool(shared),
            "tracker_exists": tracker.exists(), "archive_name": archive.name,
            "firms_backup_name": firms_backup.name,
            "_firms_text": updated}


def apply_season(profile_dir, firms_path, year, shared=False, confirm_shared=False):
    profile_dir, firms_path = Path(profile_dir), Path(firms_path)
    plan = preview(profile_dir, firms_path, year, shared)
    if shared and not confirm_shared:
        raise ValueError("This profile uses shared firms.yaml. Confirm before changing shared search settings.")
    lock = profile_dir / ".run.lock"
    if lock.exists():
        try:
            pid = int(lock.read_text().split()[0])
        except (OSError, ValueError, IndexError):
            raise ValueError("A run lock is present. Start a new season after it ends.") from None
        if pid != os.getpid():
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            except PermissionError:
                raise ValueError("A run is going for this person. Start a new season after it ends.") from None
            else:
                raise ValueError("A run is going for this person. Start a new season after it ends.")
    tracker = profile_dir / "tracker.csv"
    archive = profile_dir / plan["archive_name"]
    firms_backup = firms_path.with_name(plan["firms_backup_name"])
    history = profile_dir / "status_history.json"
    history_archive = profile_dir / f"status_history.season-{plan['old_year']}.json"
    if history.exists() and history_archive.exists():
        raise ValueError(f"Season history archive already exists: {history_archive.name}")

    # All validation and conflict checks happen before any file changes.
    if tracker.exists():
        shutil.copy2(tracker, archive)
    if history.exists():
        shutil.copy2(history, history_archive)
    shutil.copy2(firms_path, firms_backup)
    original_tracker = tracker.read_bytes() if tracker.exists() else None
    original_firms = firms_path.read_bytes()
    try:
        _atomic_write(tracker, _empty_tracker_bytes(tracker))
        _atomic_write(firms_path, plan.pop("_firms_text").encode("utf-8"))
    except Exception:
        if original_tracker is None:
            tracker.unlink(missing_ok=True)
        else:
            _atomic_write(tracker, original_tracker)
        _atomic_write(firms_path, original_firms)
        raise
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def _shared_firms_path(root, data_root, create=False):
    root, data_root = Path(root), Path(data_root)
    target = data_root / "firms.yaml"
    if target.exists():
        return target
    source = root / "firms.yaml"
    if not create or data_root == root:
        return source
    # Import only after an explicit apply. Importing paths.py can create this copy as a side effect.
    import paths
    return paths.shared_firms(root=root, data_root=data_root)


def _settings_paths(name, create_shared=False):
    person_dir = PROFILES / name
    local = person_dir / "firms.yaml"
    if local.is_file():
        return person_dir, local, False
    shared = _shared_firms_path(ROOT, DATA_ROOT, create_shared)
    return person_dir, shared, True


def _web_paths(web, name, create_shared=False):
    person_dir = Path(web.folder(name))
    local = person_dir / "firms.yaml"
    if local.is_file() or name == web.ROOT_NAME:
        return person_dir, local, False
    shared = _shared_firms_path(web.ROOT, web.DATA_ROOT, create_shared)
    return person_dir, shared, True


def _public(plan):
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def handle_get(web, name, args):
    person_dir, firms_path, shared = _web_paths(web, name)
    raw_year = (args.get("year") or [None])[0]
    if raw_year is None:
        try:
            config = yaml.safe_load(firms_path.read_text(encoding="utf-8")) or {}
            raw_year = int((config.get("search") or {}).get("year")) + 1
        except (OSError, TypeError, ValueError, yaml.YAMLError):
            raw_year = 2028
    return _public(preview(person_dir, firms_path, raw_year, shared))


def handle_post(web, name, args):
    person_dir, firms_path, shared = _web_paths(web, name)
    confirm_shared = bool(args.get("confirm_shared"))
    if not shared and confirm_shared:
        raise ValueError("This profile uses its own firms.yaml. Refresh the preview before continuing.")
    if shared and not confirm_shared:
        raise ValueError("This profile uses shared firms.yaml. Confirm before changing shared search settings.")
    before = preview(person_dir, firms_path, args.get("year"), shared)
    if args.get("expected_old_year") is not None and int(args["expected_old_year"]) != before["old_year"]:
        raise ValueError("Search settings changed since the preview. Preview the season change again.")
    with web.LOCK:
        web.check_idle(name)
        if web.terminal_run(name):
            raise ValueError("A run is going for this person. Start a new season after it ends.")
        person_dir, firms_path, shared = _web_paths(web, name, create_shared=True)
        return apply_season(person_dir, firms_path, args.get("year"), shared,
                            confirm_shared)


def main(argv=None):
    p = argparse.ArgumentParser(description="Start a new recruiting season (dry run unless --apply).")
    p.add_argument("--profile", required=True)
    p.add_argument("--year", required=True, type=int)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args(argv)
    if not (PROFILES / a.profile / "profile.yaml").is_file():
        p.error(f"No profile '{a.profile}'. Create one with python new_profile.py {a.profile}")
    person_dir, firms_path, shared = _settings_paths(a.profile)
    plan = preview(person_dir, firms_path, a.year, shared)
    print(f"Season {plan['old_year']} -> {plan['year']}")
    print(f"Tracker: {plan['rows']} rows; archive: {plan['archive_name']}")
    print(f"Search settings: {'shared' if shared else 'profile-specific'} firms.yaml")
    if not a.apply:
        print("Dry run. Add --apply to make these changes.")
        return 0
    confirm_shared = False
    if shared:
        confirm_shared = input("This changes shared search settings for all profiles. Continue? [y/N] ").strip().lower() in ("y", "yes")
        if not confirm_shared:
            print("Cancelled.")
            return 1
    if shared:
        person_dir, firms_path, shared = _settings_paths(a.profile, create_shared=True)
    apply_season(person_dir, firms_path, a.year, shared, confirm_shared)
    print("New season started.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

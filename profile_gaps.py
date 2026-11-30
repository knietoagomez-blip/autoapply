"""R8: before a batch, which profile keys do the next jobs' forms usually ask for that are blank?

Read only. Looks at the forms HandsOff saw before (filled_fields.json, filled_fields/<n>.json from the review
queue, debug_fields.json), maps each field label to a profile key (the same label patterns as
generic.TEXT_FIELDS, profile_fields.TEXT_FIELDS, plus dates and uploads), keeps the forms whose job system
matches one of the next 10 "new" rows (ats column, else ats.for_row), and returns the blank keys, most
asked first. Only key names go out, never values. No history or no new rows = no keys.

GET /api/profile-gaps (webext). Never imports paths.py or generic.py (web.py loads this through webext).
"""
import csv
import json
import re
from pathlib import Path

import yaml

import ats
import profile_fields

NEXT = 10
MAX_FILES = 60

# Kept equal to generic.TEXT_FIELDS (test_profile_gaps checks); generic.py can't be imported by the web app.
TEXT_FIELDS = [
    (r"first name|given name", "first_name"),
    (r"last name|family name|surname", "last_name"),
    (r"e-?mail", "email"),
    (r"full (legal )?name|^\s*signature|e-?signature", "full_name"),
    (r"^(?!.*ext).*(phone|mobile)", "phone"),
    (r"address( line)? ?1|street", "address1"),
    (r"mailing address|full address|home address|current address|permanent address|^\W*address\W*$", "_full_address"),
    (r"\bcity\b", "city"),
    (r"^(?!.*exten).*(zip|postal)", "postal_code"),
    (r"school|university|college|institution", "school"),
    (r"\bgpa\b|grade point|overall result", "gpa"),
    (r"linked ?in", "linkedin_url"),
    (r"^\W*(discipline|major|field of study|area of study)\W*$", "major"),
    (r"preferred (first )?name|nick ?name", "first_name"),
]
EXTRA = [  # dates.py and the upload boxes
    (r"graduat", "grad_year"),
    (r"\bstate\b|province", "state"),
    (r"\bcountry\b(?!.*citizen)", "country"),
    (r"\bdegree\b", "degree"),
]
ALIASES = {"full_name": ("first_name", "last_name"), "_full_address": ("address1", "city", "postal_code")}
UPLOADS = (("resume|cv\\b", "resume_path"), ("transcript", "transcript_path"), ("cover letter", "cover_letter_path"))
SHORT = 60  # school / major only from short labels (a visa question can mention "university")


def _rules():
    out = [(re.compile(p, re.I), k) for p, k in TEXT_FIELDS]
    for p, k in profile_fields.TEXT_FIELDS:
        out.append((re.compile(p) if k in profile_fields.CASE_SENSITIVE else re.compile(p, re.I), k))
    out += [(re.compile(p, re.I), k) for p, k in EXTRA]
    return out


RULES = _rules()


def keys_for(label):
    """Profile keys a field label asks for (first matching pattern, like generic.fill_text)."""
    label = " ".join(str(label or "").split())
    if not label:
        return ()
    for rx, key in RULES:
        if key in ("school", "major", "minor", "skills") and len(label) > SHORT:
            continue
        if rx.search(label):
            return ALIASES.get(key, (key,))
    return ()


def _load(p):
    try:
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def snapshots(folder):
    """[(url, set of profile keys the form asked for)] from the saved form files in a person's folder."""
    folder = Path(folder)
    files = [folder / "filled_fields.json", folder / "debug_fields.json"]
    tabs = folder / "filled_fields"
    if tabs.is_dir():
        files += sorted(p for p in tabs.glob("*.json") if p.name != "index.json")[:MAX_FILES]
    out = []
    for f in files:
        data = _load(f)
        if not data or not isinstance(data.get("fields"), list):
            continue
        asked = set()
        for fld in data["fields"]:
            if not isinstance(fld, dict):
                continue
            src = str(fld.get("source") or "")
            if src.startswith("profile:"):
                asked.add(src.split(":", 1)[1])
            elif src.startswith("upload:"):
                kind = src.split(":", 1)[1]
                asked.add(f"{kind}_path" if kind in ("resume", "transcript") else "cover_letter_path" if "cover" in kind else "")
            if fld.get("kind") == "file" or fld.get("type") == "file":
                continue
            asked.update(keys_for(fld.get("label")))
        for fi in data.get("file_inputs") or []:
            ctx = str((fi or {}).get("ctx") or "")
            for pat, key in UPLOADS:
                if re.search(pat, ctx, re.I):
                    asked.add(key)
                    break
        asked.discard("")
        out.append((str(data.get("url") or ""), asked))
    return out


def next_rows(tracker, n=NEXT):
    try:
        with Path(tracker).open(newline="", encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if (r.get("status") or "").strip() == "new"]
    except OSError:
        return []
    return rows[:n]


def _system(row):
    return (row.get("ats") or "").strip() or ats.for_row(row)


def blank(profile, key):
    v = (profile or {}).get(key)
    if isinstance(v, (list, tuple)):
        return not any(str(x).strip() for x in v)
    return v is None or (isinstance(v, str) and not v.strip())


def gaps(folder, profile, tracker):
    rows = next_rows(tracker)
    if not rows:
        return {"keys": [], "jobs": 0, "forms": 0}
    want = {_system(r) for r in rows} - {"Unknown", "Other", ""}
    seen = snapshots(folder)
    use = [asked for url, asked in seen if not want or ats.from_url(url) in want or not url]
    if not use:
        use = [asked for _u, asked in seen]  # no form from these systems yet: what forms in general ask
    count = {}
    for asked in use:
        for k in asked:
            if blank(profile, k):
                count[k] = count.get(k, 0) + 1
    keys = sorted(count, key=lambda k: (-count[k], k))
    return {"keys": keys, "jobs": len(rows), "forms": len(use)}


def handle_get(web, name, args):
    folder = web.folder(name)
    try:
        profile = yaml.safe_load((folder / "profile.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        profile = {}
    return gaps(folder, profile if isinstance(profile, dict) else {}, web.tracker_file(name))

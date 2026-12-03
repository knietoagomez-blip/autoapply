"""Outreach (SKELETON ONLY, Dec 3 2026, T3). Nothing here searches, emails or contacts anyone.

The later project: for firms the person applied to, find people who work there (alumni, analysts on the desk),
help write a short cold email, and track who was written to, follow-ups and replies. Plan and open questions:
"HandsOff: future projects (filling window, outreach)" doc, and docs/plans/outreach.md.

What exists now is the data shape and the pieces later work plugs into:
  - profiles/<name>/outreach.json (git-ignored with profiles/, 0600): {"people": [Prospect...]}.
  - Prospect: firm, name, role, email, linkedin, source ("firms" = typed on the Firms screen, later "search"),
    status (STATUSES), draft {subject, body}, sent_on, follow_up (YYYY-MM-DD), notes, added.
  - from_firm_contacts(): the contacts already saved on the Firms screen, as prospects (read only).
  - find_people(), write_draft(), send(): not built. They raise NotBuilt so nothing can call them by accident.
No route, no screen and no scheduler use this module yet; apply.py and find_jobs.py never import it.
Rules for when it is built: the person approves every email before it goes; never send from a run; respect
each site's terms (no scraping LinkedIn); keep found addresses on this computer only.
"""
import json
import os
import tempfile
import threading
from datetime import date
from pathlib import Path

NAME = "outreach.json"
STATUSES = ("idea", "drafted", "sent", "replied", "not_now")
FIELDS = ("firm", "name", "role", "email", "linkedin", "source", "status", "sent_on", "follow_up", "notes", "added")
LOCK = threading.Lock()


class NotBuilt(RuntimeError):
    """This part of outreach is planned, not built."""


def load(folder):
    try:
        data = json.loads((Path(folder) / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    people = data.get("people") if isinstance(data, dict) else None
    return [p for p in people if isinstance(p, dict)] if isinstance(people, list) else []


def prospect(firm, name, role="", source="firms", **extra):
    """A clean prospect record (no I/O)."""
    p = {k: "" for k in FIELDS}
    p.update(firm=str(firm or "").strip(), name=str(name or "").strip(), role=str(role or "").strip(),
             source=source, status="idea", added=date.today().isoformat())
    for k, v in extra.items():
        if k in FIELDS and isinstance(v, str):
            p[k] = v.strip()
    if p["status"] not in STATUSES:
        raise ValueError("Unknown status.")
    p["draft"] = {"subject": "", "body": ""}
    return p


def save(folder, people):
    folder = Path(folder)
    with LOCK:
        fd, tmp = tempfile.mkstemp(prefix=".outreach.", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"people": people}, fh, ensure_ascii=False, indent=1)
            os.chmod(tmp, 0o600)
            os.replace(tmp, folder / NAME)
        finally:
            Path(tmp).unlink(missing_ok=True)


def from_firm_contacts(notes):
    """Prospects from firm_notes.load(folder) (the Firms screen), without writing anything."""
    out = []
    for n in (notes or {}).values():
        if not isinstance(n, dict):
            continue
        for c in n.get("contacts") or []:
            if isinstance(c, dict) and c.get("name"):
                out.append(prospect(n.get("name", ""), c["name"], c.get("role", ""), follow_up=c.get("follow_up", ""),
                                    notes=c.get("how", "")))
    return out


def find_people(firm, school=""):
    """Later: people at `firm` (alumni of `school` first) from a source the person turns on."""
    raise NotBuilt("Finding people is not built yet.")


def write_draft(person_profile, prospect_record, job=None):
    """Later: a short first email for the person to edit and approve."""
    raise NotBuilt("Drafting emails is not built yet.")


def send(prospect_record, approved=False):
    """Later: send one approved email from the person's own mailbox. Never without approved=True."""
    raise NotBuilt("Sending is not built yet.")

"""M3: "Suggested early programs": insight, diversity, early-ID and fellowship programs from early_calendar.json, so a student
can put them in Programs before the application opens. Tracking only: adding one writes a Programs row (status opening_soon,
deadline Needs Verification, source_url = the page that sourced it) and nothing else. Programs are never auto-applied
(program_guard refuses their links). Does not import paths.py.

GET /api/early-programs -> {items: [{id, firm, program, kind, class_years, url, source_url, verified_on, note, next_open,
  basis, approximate, in_programs}], class_year}
POST /api/early-programs/add {id} -> {row, created}  (a second add changes nothing)
"""
from datetime import date

import opens_soon
import programs

KINDS = ("insight", "diversity", "early_id", "fellowship")
TYPE_OF = {"insight": "insight", "diversity": "diversity", "early_id": "insight", "fellowship": "fellowship"}


def _entries():
    return [e for e in opens_soon.load_entries() if e["kind"] in KINDS]


def _in_programs(web, name):
    import program_guard
    rows = programs.list_rows(programs.db_path(web.DATA_ROOT), name)
    keys = {programs.key_of(r["organization"], r["name"]) for r in rows}
    links = {program_guard.clean(r[c]) for r in rows for c in ("url", "source_url") if r[c]}
    return keys, links


def _have(e, keys, links):
    import program_guard
    return programs.key_of(e["firm"], e["program"]) in keys or program_guard.clean(e["url"]) in links


def handle_list(web, name, args):
    web.folder(name)
    p = opens_soon._prefs(web, name)
    keys, links = _in_programs(web, name)
    today = date.today().isoformat()
    items = []
    for e in opens_soon.for_class_year(_entries(), p.get("class_year")):
        est = opens_soon.estimated_open(e, today)
        items.append({"id": e["id"], "firm": e["firm"], "program": e["program"], "kind": e["kind"],
                      "class_years": e["class_years"], "url": e["url"], "source_url": e["source_url"],
                      "verified_on": e.get("verified_on", ""), "note": e.get("note", ""),
                      "next_open": est["date"] if est else "", "approximate": bool(est and est["approximate"]),
                      "basis": opens_soon.BASIS_TEXT[est["basis"]] if est else "",
                      "in_programs": _have(e, keys, links)})
    items.sort(key=lambda i: (i["in_programs"], i["next_open"] or "9999", i["firm"].casefold(), i["program"].casefold()))
    return {"items": items, "class_year": p.get("class_year") or ""}


def handle_add(web, name, body):
    web.folder(name)
    eid = (body or {}).get("id")
    e = next((x for x in _entries() if x["id"] == eid), None)
    if e is None:
        raise ValueError("Pick a program from the list.")
    keys, links = _in_programs(web, name)
    if _have(e, keys, links):
        rows = programs.list_rows(programs.db_path(web.DATA_ROOT), name)
        mine = next((r for r in rows if programs.key_of(r["organization"], r["name"]) == programs.key_of(e["firm"], e["program"])), None)
        if mine:
            return {"row": mine, "created": False}
    rec = {"name": e["program"], "organization": e["firm"], "type": TYPE_OF[e["kind"]], "url": e["url"],
           "deadline": "Needs Verification", "status": "opening_soon", "source_url": e["source_url"],
           "priority": "monitor", "notes": "Added from Suggested early programs. Check the firm's site for dates."}
    row, created = programs.add_one(web.DATA_ROOT, name, rec)
    return {"row": row, "created": created}

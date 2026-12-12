"""M3: routes for assessment due dates (the store is assessment_dates.py). Allowed during a run: apply.py never reads it.

GET /api/assessments -> {items, vendors, prep: {vendor: https url}}
POST /api/assessments {action: add, firm, vendor, due, url?} | {action: done, id, done?} | {action: remove, id}
"""
import assessment_dates as ad


def _listing(web, name):
    items = sorted(ad.load(web.folder(name))["items"], key=lambda i: (bool(i.get("done")), str(i.get("due") or "")))
    return {"items": items, "vendors": ad.VENDORS, "prep": ad.PREP_LINKS}


def handle_get(web, name, args):
    return _listing(web, name)


def handle_post(web, name, body):
    body = body or {}
    folder = web.folder(name)
    action = body.get("action")
    try:
        if action == "add":
            if str(body.get("vendor") or "") not in ad.VENDORS:
                raise ValueError("Pick the assessment vendor from the list.")
            ad.add(folder, {"firm": body.get("firm"), "vendor": body.get("vendor"), "due": body.get("due"),
                            "url": body.get("url") or "", "source": "manual"})
        elif action == "done":
            ad.set_done(folder, str(body.get("id") or ""), body.get("done") is not False)
        elif action == "remove":
            ad.remove(folder, str(body.get("id") or ""))
        else:
            raise ValueError("Unknown action.")
    except KeyError as e:
        raise ValueError(str(e.args[0] if e.args else "No such assessment."))
    return _listing(web, name)

"""Bulk actions on tracker rows: skip, mark sent, retry later, remove, and Undo (T39).

POST /api/bulk {urls, action} with action skip | sent | retry | remove, or {items, action: "restore"}.
"remove" takes the rows out of tracker.csv and keeps a short record of each in removed.json (removed.py),
so a later job search doesn't add the same job back; Undo puts the row back where it was.
Only the web app calls this. It never starts a run and never submits anything: it changes the status
column, the same as the per-row status menu. Refused while a run is going for that person.
Reply: the tracker (like /api/tracker) plus done, refused [{url, why}] and undo [{url, status,
approved_at, now}] (what each changed row was before, and what the action set it to).
"""
from datetime import datetime

import approval
import removed
from csvstore import load_rows, save_rows

ACTIONS = {"skip": "skipped", "sent": "submitted", "retry": "retry_later"}
MAX_URLS = 5000


def _text(v):
    return v if isinstance(v, str) else ""


def _plan(rows, urls, action, gated):
    """Change rows in place. Returns (undo items, refused [(url, why)])."""
    target = ACTIONS[action]
    undo, refused = [], []
    for url in dict.fromkeys(urls):
        matches = [r for r in rows if r.get("url") == url]
        if not url or not matches:
            refused.append((url, "not in the tracker"))
            continue
        old = matches[0].get("status") or ""
        old_ok = _text(matches[0].get("approved_at"))
        sent = any(r.get("status") in approval.SENT for r in matches)
        why = None
        if action == "sent":
            if any(r.get("status") == "submitted" for r in matches):
                why = "already marked sent"
        elif sent:
            why = "may already be sent"
        elif action == "retry" and gated and not all(_text(r.get("approved_at")).strip() for r in matches):
            why = "Approve it first"
        if why:
            refused.append((url, why))
            continue
        for r in matches:
            r["status"] = target
            if action == "skip" and gated:
                r["approved_at"] = ""  # same as approval.mark: skipping takes the approval back
        undo.append({"url": url, "status": old, "approved_at": old_ok, "now": target})
    return undo, refused


def _remove(rows, urls):
    """Take rows out in place. Returns (undo items, refused, the removed rows)."""
    undo, refused, gone = [], [], []
    for url in dict.fromkeys(urls):
        at = [i for i, r in enumerate(rows) if r.get("url") == url]
        if not url or not at:
            refused.append((url, "not in the tracker"))
            continue
        for i in reversed(at):
            gone.append(rows.pop(i))
            undo.append({"url": url, "now": "removed", "row": gone[-1], "at": i})
    undo.sort(key=lambda u: u["at"])
    return undo, refused, gone


def _put_back(rows, it):
    row = it.get("row")
    if not isinstance(row, dict) or row.get("url") != it["url"] or any(r.get("url") == it["url"] for r in rows):
        return False  # already back, or added again since: never make a duplicate
    clean = {str(k): v if isinstance(v, str) else "" for k, v in row.items()}
    at = it.get("at")
    rows.insert(at if isinstance(at, int) and 0 <= at <= len(rows) else len(rows), clean)
    return True


def _restore(rows, items):
    done = 0
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("url"), str):
            continue
        if it.get("now") == "removed":
            done += _put_back(rows, it)
            continue
        status, now = it.get("status"), it.get("now")
        if not isinstance(status, str) or not status or now not in ACTIONS.values():
            continue
        matches = [r for r in rows if r.get("url") == it["url"]]
        if not matches or any(r.get("status") != now for r in matches):
            continue  # changed since: never undo a later change
        for r in matches:
            r["status"] = status
            if "approved_at" in it and (_text(it["approved_at"]) or "approved_at" in r):
                r["approved_at"] = _text(it["approved_at"])
        done += 1
    return done


def handle(web, name, args):
    action = args.get("action")
    if action not in ACTIONS and action not in ("restore", "remove"):
        raise ValueError("Unknown action.")
    key = "items" if action == "restore" else "urls"
    picked = args.get(key)
    if not isinstance(picked, list) or not picked or len(picked) > MAX_URLS:
        raise ValueError("No jobs were picked.")
    if action != "restore" and not all(isinstance(u, str) for u in picked):
        raise ValueError("No jobs were picked.")
    path = web.tracker_file(name)
    with web.LOCK:  # a run can't start between the check and the save
        web.check_idle(name)
        rows = load_rows(path)
        if action == "restore":
            n = _restore(rows, picked)
            undo, refused = [], []
            back = [it["url"] for it in picked if isinstance(it, dict) and it.get("now") == "removed"
                    and isinstance(it.get("url"), str)]
            if back:
                removed.forget(web.folder(name), back)
        elif action == "remove":
            undo, refused, gone = _remove(rows, picked)
            n = len({u["url"] for u in undo})
            if gone:
                removed.remember(web.folder(name), gone)
        else:
            undo, refused = _plan(rows, picked, action, web.needs_approval(name))
            n = len(undo)
        if n:
            save_rows(rows, path)
    return {**web.tracker(name), "done": n,
            "refused": [{"url": u, "why": w} for u, w in refused], "undo": undo}

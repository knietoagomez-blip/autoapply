"""M4: thank-you note drafts for interviews. NOTHING IS SENT: the person copies the text. The default draft is a
fixed template (no key, no network); `ai=true` asks Claude through ai_client, sending only the firm name, the
interview date, the contact name, the interview note and the person's first name, after a click.

due(): interviews from firm_notes dated today-14 to yesterday with no draft or dismissal yet.
Store: profiles/<name>/thankyou.json {"drafts": [{id, firm, interview_date, to, draft: {subject, body},
status: drafted|copied|dismissed, added}]} (0600, never in a support report). The `draft` shape equals
outreach.prospect()["draft"]. Routes: GET /api/thankyou, POST /api/thankyou {action: draft|copied|dismiss, firm,
date, contact, ai}. Does not touch outreach.write_draft / send. Never imports paths.py.
"""
import hashlib
from datetime import date, timedelta
from pathlib import Path

import yaml

import ai_client
import draft_store
import firm_notes

NAME = "thankyou.json"
KEY = "drafts"
STATUSES = ("drafted", "copied", "dismissed")
WINDOW_DAYS = 14
MAX_ITEMS = 300
SYSTEM = ("Write a short thank-you email (60 to 110 words) from a student to someone who interviewed them. Plain, warm, "
          "specific, first person, no em dashes, no invented facts beyond the inputs. Mark any guess with [check]. "
          "Reply with a first line 'Subject: ...' and then the email body.")


def first_name(folder):
    try:
        data = yaml.safe_load((Path(folder) / "profile.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return ""
    return str(data.get("first_name") or "").strip()[:60] if isinstance(data, dict) else ""


def _id(firm, day):
    return hashlib.sha256(f"{firm_notes.key(firm)}|{day}".encode()).hexdigest()[:12]


def _long(day):
    d = date.fromisoformat(day)
    return f"{d.strftime('%B')} {d.day}"


def load(folder):
    return draft_store.read(folder, NAME, KEY)


def due(web, name, today=None):
    today = today or date.today()
    lo, hi = (today - timedelta(days=WINDOW_DAYS)).isoformat(), (today - timedelta(days=1)).isoformat()
    folder = web.folder(name)
    seen = {x.get("id") for x in load(folder)}
    out = []
    for k, n in firm_notes.load(folder).items():
        if not isinstance(n, dict):
            continue
        for d in n.get("interviews") or []:
            day = d.get("date") if isinstance(d, dict) else None
            if isinstance(day, str) and lo <= day <= hi and _id(n.get("name") or k, day) not in seen:
                out.append({"firm": n.get("name") or k, "date": day, "note": d.get("note") or ""})
    return sorted(out, key=lambda x: (x["date"], x["firm"].casefold()))


def template(firm, day, contact, me):
    to = contact.strip() or "there"
    body = (f"Hello {to},\n\nThank you for taking the time to speak with me on {_long(day)}. I enjoyed learning more about "
            f"the team and the work at {firm}, and our conversation made me even more interested in the role.\n\n"
            f"I would be glad to share anything else that would be helpful. Thank you again for your time and consideration.\n\n"
            f"Best,\n{me}".rstrip())
    return {"subject": f"Thank you, {firm}", "body": body}


def ai_draft(web, name, firm, day, contact, note, me):
    prompt = "\n".join([f"Firm: {firm}", f"Interview date: {day}", f"Interviewer: {contact or 'not named'}",
                        f"What we discussed or the round: {note or 'not given'}", f"Student first name: {me or 'not given'}"])
    text = ai_client.complete(web, name, SYSTEM, prompt, max_tokens=500)
    subject, body = "", text
    first, _, rest = text.partition("\n")
    if first.lower().startswith("subject:"):
        subject, body = first.split(":", 1)[1].strip(), rest.strip()
    return {"subject": subject or f"Thank you, {firm}", "body": body}


def _check(firm, day):
    """(firm, day) from a request: a firm name up to 200 characters and a real YYYY-MM-DD date."""
    firm = str(firm or "").strip()
    day = str(day or "")
    try:
        if len(day) != 10 or date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except ValueError:
        raise ValueError("Pick a valid interview date.") from None
    if not firm_notes.key(firm) or len(firm) > 200:
        raise ValueError("Pick a firm.")
    return firm, day


def draft(web, name, firm, day, contact="", ai=False, today=None):
    firm, day = _check(firm, day)
    contact = str(contact or "").strip()[:200]
    folder = web.folder(name)
    me = first_name(folder)
    note = ""
    n = firm_notes.load(folder).get(firm_notes.key(firm)) or {}
    for d in n.get("interviews") or []:
        if isinstance(d, dict) and d.get("date") == day:
            note = d.get("note") or ""
    body = ai_draft(web, name, firm, day, contact, note, me) if ai else template(firm, day, contact, me)
    item = {"id": _id(firm, day), "firm": firm, "interview_date": day, "to": contact, "draft": body,
            "status": "drafted", "added": (today or date.today()).isoformat()}
    with draft_store.LOCK:
        items = [x for x in load(folder) if x.get("id") != item["id"]]
        items.append(item)
        draft_store.write(folder, NAME, KEY, items[-MAX_ITEMS:])
    return item


def set_status(web, name, firm, day, status):
    if status not in STATUSES:
        raise ValueError("Unknown status.")
    firm, day = _check(firm, day)
    folder = web.folder(name)
    i = _id(firm, day)
    with draft_store.LOCK:
        items = load(folder)
        hit = next((x for x in items if x.get("id") == i), None)
        if hit is None:
            if status != "dismissed":
                raise ValueError("Draft the note first.")
            hit = {"id": i, "firm": str(firm), "interview_date": day, "to": "", "draft": {"subject": "", "body": ""},
                   "added": date.today().isoformat()}
            items.append(hit)
        hit["status"] = status
        draft_store.write(folder, NAME, KEY, items[-MAX_ITEMS:])
    return hit


def listing(web, name, today=None):
    folder = web.folder(name)
    return {"due": due(web, name, today), "drafts": [x for x in load(folder) if x.get("status") in ("drafted", "copied")],
            "ai": ai_client.available(web, name)}


def handle_get(web, name, args):
    return listing(web, name)


def handle_post(web, name, args):
    action = str(args.get("action") or "")
    if action == "draft":
        return {"draft": draft(web, name, args.get("firm"), args.get("date"), args.get("contact") or "", args.get("ai") is True)}
    if action in ("copied", "dismiss"):
        return {"draft": set_status(web, name, args.get("firm"), args.get("date"), "dismissed" if action == "dismiss" else "copied")}
    raise ValueError("Unknown action.")

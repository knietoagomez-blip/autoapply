"""M4: "Why this firm and this desk" drafts. DRAFTS ONLY: the text is shown in an editable box. It is never filled
into a form, never saved into answers by itself and never sent. Only a click on "Save as essay" writes it (as an essay
in profile.yaml, through profile_edit, refused during a run).

What goes to Claude (ai_client sends only what is built here, and only after a click): the firm's about text (up to
1,200 characters), up to 8 headlines (title + date), the desk, and from profile.yaml only `school`, `major`,
`class_year`. Never profile.yaml as a whole, secrets, resumes or answers.
Store: profiles/<name>/drafts.json {"why": [{id, firm, desk, text, added, model}]} (newest 200).
Routes: POST /api/prep/why {firm, desk}, POST /api/prep/why/save-essay {id, text}. Never imports paths.py.
"""
import hashlib
import re
import time
from datetime import date
from pathlib import Path

import yaml

import ai_client
import draft_store
import firm_info
import firm_news
import firm_notes
from webext import Conflict

NAME = "drafts.json"
KEY = "why"
MAX_ITEMS = 200
MAX_ABOUT = 1200
MAX_NEWS = 8
PROFILE_KEYS = ("school", "major", "class_year")
SYSTEM = ("Draft a 120 to 180 word answer to 'Why this firm and this desk' for a student. Plain, specific, first person, "
          "no em dashes, no invented facts beyond the inputs. Mark any guess with [check].")


def profile_fields(folder):
    """Only the named keys from profile.yaml, as short text."""
    try:
        data = yaml.safe_load((Path(folder) / "profile.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: str(data[k]).strip()[:120] for k in PROFILE_KEYS if data.get(k) not in (None, "")}


def build_prompt(firm, desk, about, headlines, profile):
    """The whole user message. This is the only thing sent besides SYSTEM."""
    lines = [f"Firm: {firm}", f"Desk: {desk or 'not specified'}"]
    if about:
        lines.append("About the firm: " + about[:MAX_ABOUT])
    heads = [f"- {h['title']} ({h['date']})" for h in (headlines or [])[:MAX_NEWS] if h.get("title")]
    if heads:
        lines.append("Recent headlines:\n" + "\n".join(heads))
    for k, label in (("school", "School"), ("major", "Major"), ("class_year", "Class year")):
        if profile.get(k):
            lines.append(f"{label}: {profile[k]}")
    return "\n".join(lines)


def _id(firm, desk, text):
    return hashlib.sha256(f"{firm_notes.key(firm)}|{desk}|{time.time_ns()}|{text}".encode()).hexdigest()[:12]


def drafts_for(folder, firm):
    k = firm_notes.key(firm)
    return [d for d in draft_store.read(folder, NAME, KEY) if firm_notes.key(d.get("firm")) == k]


def draft(web, name, firm, desk):
    firm = str(firm or "").split("|")[0].strip()
    desk = str(desk or "").strip()
    if not firm or len(firm) > 200 or len(desk) > 120:
        raise ValueError("Pick a firm and a desk.")
    folder = web.folder(name)
    e = firm_info.info(web.DATA_ROOT, firm, fetch=False)
    about = firm_info.own(folder).get(firm_info.key(firm)) or (e or {}).get("extract", "")
    news = firm_news.headlines(web.DATA_ROOT, firm, fetch=False)["items"]
    prompt = build_prompt(firm, desk, str(about or ""), news, profile_fields(folder))
    text = ai_client.complete(web, name, SYSTEM, prompt, max_tokens=700)
    item = {"id": _id(firm, desk, text), "firm": firm, "desk": desk, "text": text,
            "added": date.today().isoformat(), "model": ai_client.MODEL}
    with draft_store.LOCK:
        items = draft_store.read(folder, NAME, KEY)
        items.append(item)
        draft_store.write(folder, NAME, KEY, items[-MAX_ITEMS:])
    return item


def handle_why(web, name, args):
    return {"draft": draft(web, name, args.get("firm"), args.get("desk"))}


def short_name(firm):
    s = re.sub(r"\b(inc|llc|ltd|plc|corp|corporation|group|co|company|& co)\b\.?", "", str(firm), flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"[^\w& ]", " ", s)).strip() or str(firm)


def handle_save_essay(web, name, args):
    """Add the (edited) draft as an essay: keywords ["why", <firm short name>]. Same path as /api/profile/essays."""
    import profile_edit
    folder = web.folder(name)
    item = next((d for d in draft_store.read(folder, NAME, KEY) if d.get("id") == args.get("id")), None)
    if item is None:
        raise ValueError("That draft is gone. Draft it again.")
    text = str(args.get("text") if args.get("text") is not None else item.get("text") or "").strip()
    if not text:
        raise ValueError("The draft is empty.")
    if "[check]" in text.lower():
        raise ValueError("Check each [check] mark, then delete it before saving.")
    raw = profile_edit._raw(web, name)  # _save takes web.LOCK, checks the run and the base hash itself
    n = len(profile_edit.view(raw)["essays"])
    view = profile_edit._save(web, name, {
        "base": profile_edit.digest(raw),
        "essays": [{"orig": i} for i in range(n)] + [{"orig": None, "keywords": ["why", short_name(item["firm"])], "answer": text}],
    }, ("essays",))
    return {"ok": True, "essays": len(view["essays"])}

"""M4: the interview prep page for one firm. GET /api/prep?firm=NAME -> one dict the page shows and prints.

about (firm_info, cached or looked up), news (firm_news, titles only), jobs (tracker rows at the firm, each with a
role), desks (the roles those jobs fall under), technicals (topic names per role from prep_technicals.yaml, our own
wording), behavioral, contacts / notes / interviews (firm_notes), assessments (assessment_dates for those jobs or
this firm), drafts (saved "why this firm" drafts) and thankyou (thank-you drafts for this firm).
Read only: nothing is sent, nothing is written. Never imports paths.py or tracker.py.
"""
import re
from pathlib import Path

import yaml

import ai_client
import assessment_dates
import firm_info
import firm_news
import firm_notes
import job_labels
import thankyou
import why_firm

TECHNICALS = Path(__file__).resolve().parent / "prep_technicals.yaml"
GUESS = (
    ("S&T", r"sales\s*(&|and)\s*trading|\bs&t\b|trading|\bmarkets?\b|sales"),
    ("PE", r"private equity|buyout|growth equity|\bpe\b"),
    ("Corp Dev", r"corporate development|corp(orate)? dev|strategy"),
    ("Credit", r"credit|leveraged finance|debt|lending"),
    ("Research", r"research"),
    ("Risk", r"\brisk\b"),
    ("Quant", r"quant"),
    ("AM", r"asset management|portfolio|investment management|wealth|investment manager"),
    ("Consulting", r"consult"),
    ("SWE", r"software|engineer|developer|technology"),
    ("IB", r"investment bank|m&a|mergers|advisory|coverage|capital markets|\becm\b|\bdcm\b|banking|\bib\b"),
)


def guess_role(title, desk):
    text = f"{desk or ''} {title or ''}".lower()
    for role, pat in GUESS:
        if re.search(pat, text):
            return role
    return "Other"


def technicals():
    try:
        data = yaml.safe_load(TECHNICALS.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}, []
    roles = data.get("roles") if isinstance(data.get("roles"), dict) else {}
    out = {}
    for r in job_labels.ROLES:
        items = roles.get(r)
        if isinstance(items, list):
            out[r] = [{"topic": str(i.get("topic") or ""), "why": str(i.get("why") or "")}
                      for i in items if isinstance(i, dict) and i.get("topic")]
    beh = data.get("behavioral")
    return out, [str(b) for b in beh if str(b).strip()] if isinstance(beh, list) else []


def page(web, name, firm):
    firm = str(firm or "").split("|")[0].strip()
    k = firm_notes.key(firm)
    if not k or len(firm) > 200:
        raise ValueError("Which firm?")
    folder = web.folder(name)
    notes = firm_notes.load(folder).get(k)
    notes = notes if isinstance(notes, dict) else {}
    jobs, display = [], firm
    for r in firm_notes._rows(web.tracker_file(name)):
        if firm_notes.key(r.get("firm")) != k:
            continue
        display = str(r.get("firm") or firm).split("|")[0].strip() or firm
        role = (r.get("role") or "").strip()
        role = role if role in job_labels.ROLES else guess_role(r.get("title"), r.get("desk"))
        jobs.append({"title": r.get("title") or "", "desk": r.get("desk") or "", "location": r.get("location") or "",
                     "status": r.get("status") or "", "url": r.get("url") or "", "role": role})
    display = display if jobs else (notes.get("name") or firm)
    desks = []
    for j in jobs:
        if j["role"] not in desks:
            desks.append(j["role"])
    by_role, behavioral = technicals()
    urls = {j["url"] for j in jobs if j["url"]}
    assessments = [a for a in assessment_dates.load(folder)["items"]
                   if a.get("url") in urls or firm_notes.key(a.get("firm")) == k]
    about = firm_info._reply(web, name, display, True)
    return {"firm": display, "key": k,
            "about": {"text": about["about"], "source": about["source"], "page": about["page"],
                      "website": about["website"], "status": about["status"]},
            "news": firm_news.headlines(web.DATA_ROOT, display, fetch=True),
            "contacts": [c for c in notes.get("contacts") or [] if isinstance(c, dict)],
            "notes": notes.get("notes") or "",
            "interviews": [d for d in notes.get("interviews") or [] if isinstance(d, dict)],
            "jobs": jobs, "desks": desks, "roles": list(job_labels.ROLES),
            "technicals": {r: by_role.get(r, []) for r in (desks or ["Other"])},
            "behavioral": behavioral, "assessments": assessments,
            "drafts": {"why": why_firm.drafts_for(folder, display),
                       "thankyou": [t for t in thankyou.load(folder) if firm_notes.key(t.get("firm")) == k
                                    and t.get("status") != "dismissed"]},
            "ai": ai_client.available(web, name)}


def handle_get(web, name, args):
    return page(web, name, (args.get("firm") or [""])[0])

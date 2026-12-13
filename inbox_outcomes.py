"""M2: read recruiting email and set the outcome on the matching job.

email_integration.scan() hands every message it read to process(). Each one is classified (offer, rejected, superday,
first_round, assessment, received), matched to ONE sent job in the tracker, and then either:
  * set by itself (only when the wording is strong, the match is unique, prefs.inbox_auto is on, and the job's
    outcome is blank or is the value HandsOff set earlier, as recorded in the ledger), or
  * kept as a suggestion the person applies or dismisses with one click.
An outcome the person set by hand is never overwritten. Offers and "we received your application" are always
suggestions. Nothing here sends, deletes or marks mail: Gmail / Outlook are read with their read-only scopes, and the
IMAP fallback opens INBOX read-only and fetches BODY.PEEK[].

Ledger: profiles/<name>/inbox_outcomes.json (0600, atomic, git-ignored, never in a support report):
  {"seen": [message ids, newest 5000], "auto": {url: {id, outcome, prior, prior_auto, interviewing_set, at, message_id,
   firm, kind}}, "suggestions": [{id, url, firm, kind, vendor, due, reason, received, candidates}], "no_auto": [urls]}
Does not import paths.py or tracker.py: it works through the web module (web.annotate, web.set_status, web.LOCK).
"""
import email
import email.utils
import hashlib
import imaplib
import json
import os
import re
import tempfile
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import assessment_dates
import assessments
import firm_limits
import job_labels

NAME = "inbox_outcomes.json"
LOCK = threading.Lock()
SEEN_MAX = 5000
AUTO_MAX = 500
SUGGEST_MAX = 100
RECENT_DAYS = 14
KINDS = ("received", "assessment", "first_round", "superday", "offer", "rejected")
LADDER = {"assessment": 1, "first_round": 2, "superday": 3}  # auto values only move up; rejected may follow any
SENT = ("submitted", "submitted?", "check")
RECEIVED_OK = ("check", "submitted?", "manual")  # rows where "Mark as submitted?" makes sense

# --- classification ---------------------------------------------------------------------------------------------
_P = lambda *p: re.compile("|".join(p), re.I)  # noqa: E731
PATTERNS = {
    "offer": (_P(r"\boffer\b"),
              _P(r"pleased to (extend|offer)", r"(extend|extending) (you )?(an|the|our) offer", r"offer of (employment|an internship)",
                 r"offer letter", r"we('| a)re (delighted|thrilled|excited) to offer", r"your offer")),
    "rejected": (_P(r"unfortunately", r"not moving forward", r"update on your application", r"application (status|update)",
                    r"your application", r"regret"),
                 _P(r"not (be )?(moving|proceeding|going) forward", r"will not be (moving|proceeding|progressing)", r"regret to inform",
                    r"decided (not )?to (pursue|move forward with) other", r"not (been )?selected", r"unable to (offer|move forward)",
                    r"other candidates (whose|who|that)")),
    "superday": (_P(r"super ?day", r"final round", r"final interview"),
                 _P(r"super ?day", r"final[- ]round", r"final interview", r"final stage interview")),
    "first_round": (_P(r"first[- ]round", r"phone screen", r"initial interview", r"interview invitation", r"interview"),
                    _P(r"first[- ]round", r"phone screen", r"initial (phone )?interview", r"interview invitation",
                       r"invite you to (an? )?(\w+ )?interview", r"schedule (an|your) (\w+ )?interview",
                       r"(video|virtual|phone) interview with")),
    "assessment": (_P(r"assessment", r"online test", r"coding challenge", r"hirevue", r"next steps"),
                   _P(r"online (assessment|test)", r"coding (challenge|test)", r"(complete|take|start) (the|your|a|an) [\w ]{0,30}(assessment|test)",
                      r"(numerical|verbal|logical|situational) (reasoning|judg)", r"aptitude", r"video interview", r"digital interview")),
    "received": (_P(r"thank(s| you) for applying", r"application (received|submitted)", r"received your application",
                    r"we('ve| have) received"),
                 _P(r"thank(s| you) for (applying|your (interest|application))", r"(we('ve| have)|has been) received your application",
                    r"your application (has been |was )?(received|submitted)", r"application (received|confirmation)")),
}
ORDER = ("offer", "rejected", "superday", "first_round", "assessment", "received")
_CONDITIONAL = re.compile(r"\b(if|should|may|might|once|when|unless)\b", re.I)
_LINK = re.compile(r"https?://[^\s<>\")']+", re.I)
_EXTRA_VENDOR_HOSTS = {"criteria": "Criteria", "arcticshores": "Arctic Shores"}
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_DATE_TXT = (r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?"
             r"|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})")
_DUE_DATE = re.compile(r"(?:complete(?:d)?(?: it)?|finish|submit|return|due|deadline|expires?)[^.\n]{0,40}?"
                       r"(?:by|before|on or before|no later than|on|until|:)\s+(?:\w+day,?\s+)?" + _DATE_TXT, re.I)
_DUE_REL = re.compile(r"(?:complete|finish|submit|return)[^.\n]{0,60}?within\s+(\d{1,2})\s*(calendar |business |working )?days?", re.I)
_DUE_REL2 = re.compile(r"within\s+(\d{1,2})\s*(calendar |business |working )?days?", re.I)


def _received_day(received):
    s = str(received or "").strip()
    if s:
        try:
            return email.utils.parsedate_to_datetime(s).date()
        except (TypeError, ValueError, IndexError):
            pass
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
        except ValueError:
            pass
    return date.today()


def _to_day(txt, base):
    t = txt.strip().rstrip(".")
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", t)
        if m:
            y = int(m.group(3))
            return date(y + 2000 if y < 100 else y, int(m.group(1)), int(m.group(2)))
        m = re.fullmatch(r"([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?", t, re.I)
        if m and m.group(1)[:3].lower() in _MONTHS:
            mon, d = _MONTHS[m.group(1)[:3].lower()], int(m.group(2))
            if m.group(3):
                return date(int(m.group(3)), mon, d)
            day = date(base.year, mon, d)
            return day if day >= base - timedelta(days=7) else date(base.year + 1, mon, d)
    except ValueError:
        return None
    return None


def _vendor(subject, body):
    for url in _LINK.findall(f"{subject} {body}"):
        v = assessments.vendor_from_url(url)
        if v:
            return v, True
        host = re.sub(r"^https?://", "", url).split("/")[0].lower()
        for part, name in _EXTRA_VENDOR_HOSTS.items():
            if part in host:
                return name, True
    return (assessments.name_in(f"{subject} {body}") or ""), False


def _plain(text):
    text = re.sub(r"(?is)<(style|script).*?</\1>", " ", str(text or ""))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def _drop_conditional(text):
    return " ".join(s for s in re.split(r"(?<=[.!?])\s+", text) if not _CONDITIONAL.search(s))


def classify(subject, body, sender="", received=""):
    """-> {"kind", "vendor", "due", "strength"}. kind None when it isn't one of the six."""
    subject, raw_body = str(subject or ""), str(body or "")
    text = _plain(raw_body)
    vendor, vendor_link = _vendor(subject, raw_body)
    received_phrase = bool(PATTERNS["received"][0].search(subject) or PATTERNS["received"][1].search(text))
    scan_text = _drop_conditional(text) if received_phrase else text  # "if selected we will invite you to a first round"
    kind = None
    for k in ORDER:
        subj_rx, body_rx = PATTERNS[k]
        in_body = bool(body_rx.search(text if k == "received" else scan_text))
        if k == "assessment" and vendor_link and (in_body or subj_rx.search(subject) or START_WORDS.search(scan_text)):
            kind = k
        elif k == "received":
            kind = k if received_phrase else None
        elif in_body:
            kind = k
        if kind:
            break
    if not kind:
        return {"kind": None, "vendor": "", "due": "", "strength": "weak"}
    subj_rx, body_rx = PATTERNS[kind]
    strong = bool(subj_rx.search(subject) and body_rx.search(scan_text if kind != "received" else text))
    if kind == "assessment" and vendor_link:
        strong = True
    if kind == "rejected" and re.search(r"\b(if|should)\b[^.]{0,40}unfortunately", text, re.I):
        strong = False
    due = ""
    if kind == "assessment":
        base = _received_day(received)
        m = _DUE_DATE.search(text)
        d = _to_day(m.group(1), base) if m else None
        if not d:
            r = _DUE_REL.search(text) or _DUE_REL2.search(text)
            if r:
                n = int(r.group(1))
                d = base + timedelta(days=int(n * 7 / 5) if (r.group(2) or "").strip().lower() in ("business", "working") else n)
        if d and d >= base - timedelta(days=1):
            due = d.isoformat()
    return {"kind": kind, "vendor": vendor if kind == "assessment" else "", "due": due,
            "strength": "strong" if strong else "weak"}


START_WORDS = re.compile(r"\b(assessment|test|challenge|video interview|digital interview)\b", re.I)

# --- matching ---------------------------------------------------------------------------------------------------
ATS_DOMAINS = ("myworkday.com", "workday.com", "greenhouse.io", "greenhouse-mail.io", "lever.co", "hire.lever.co", "ashbyhq.com",
               "icims.com", "smartrecruiters.com", "taleo.net", "oraclecloud.com", "successfactors.com", "jobvite.com", "avature.net",
               "brassring.com", "phenompeople.com", "eightfold.ai", "pinpointhq.com", "workable.com", "recruitee.com", "bamboohr.com")
_GENERIC = frozenset("summer analyst intern internship program associate role position application the and for with 2026 2027 2028 "
                     "off cycle spring fall winter full time part year class early careers career new york usa".split())
_SENDER_TAIL = re.compile(r"\b(recruiting|recruitment|recruiter|careers?|talent|jobs?|hr|human resources|team|university|campus|"
                          r"no ?reply|notifications?|hiring|early|talent acquisition|applicant|support)\b.*$", re.I)


def _domain(sender):
    m = re.search(r"@([A-Za-z0-9.-]+)", str(sender or ""))
    return m.group(1).lower() if m else ""


def _is_ats(domain):
    return any(domain == d or domain.endswith("." + d) for d in ATS_DOMAINS)


def _phrase_in(key, text):
    return bool(key) and f" {key} " in f" {text} "


def _firm_key(firm):
    return firm_limits.norm(str(firm or "").split("|")[0])


def _domain_firms():
    """{domain: [firm names]} from firm_domains.yaml (read once per call)."""
    try:
        import yaml
        path = Path(__file__).with_name("firm_domains.yaml")
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    out = {}
    for firm, dom in data.items():
        out.setdefault(str(dom).lower(), []).append(str(firm))
    return out


def match(item, rows, data_root=None):
    """item = {subject, body, sender, kind}. -> (row or None, candidates [rows], reason). Only one firm may match and,
    when several of its jobs are sent, the email's role words must pick one."""
    subject, sender = str(item.get("subject") or ""), str(item.get("sender") or "")
    text_norm = firm_limits.norm(f"{subject} {_plain(item.get('body'))}")
    subj_norm = firm_limits.norm(subject)
    domain = _domain(sender)
    ats = _is_ats(domain)
    display = firm_limits.norm(_SENDER_TAIL.sub("", sender.split("<")[0].strip().strip('"')))
    prefix = firm_limits.norm(re.split(r"\s[-:|]\s|:\s", subject, maxsplit=1)[0]) if re.search(r"\s[-:|]\s|:\s", subject) else ""
    label = domain.split(".")[-2] if domain.count(".") >= 1 else ""
    label = "" if ats else label
    dom_firms = {}
    if domain and not ats:
        for d, firms in _domain_firms().items():
            if domain == d or domain.endswith("." + d):
                dom_firms.update({_firm_key(f): 1 for f in firms})
    kinds = item.get("kind")
    ok_status = RECEIVED_OK if kinds == "received" else SENT
    cands = []
    for r in rows:
        status = (r.get("status") or "").strip()
        if not (status in ok_status or (kinds != "received" and (r.get("interviewing") or "").strip())):
            continue
        key = _firm_key(r.get("firm"))
        if len(key) < 3:
            continue
        compact = key.replace(" ", "")
        hit = False
        if ats:
            hit = _phrase_in(key, text_norm)
        else:
            hit = (_phrase_in(key, display) or _phrase_in(key, prefix) or (len(compact) >= 4 and label == compact)
                   or any(k and (key == k or key.startswith(k + " ") or k.startswith(key + " ")) for k in dom_firms)
                   or (_phrase_in(key, subj_norm) and bool(display or label)))
            if not hit and data_root is not None and domain:
                try:
                    import firm_info
                    host = re.sub(r"^https?://(www\.)?", "", firm_info.website(data_root, r.get("firm"), fetch=False)).split("/")[0].lower()
                    hit = bool(host) and (domain == host or domain.endswith("." + host))
                except Exception:
                    pass
        if hit:
            cands.append(r)
    if not cands:
        return None, [], "No sent job matches this email."
    firms = {_firm_key(r.get("firm")) for r in cands}
    if len(firms) > 1:  # a short name inside a longer one ("Citi" / "Citizens Bank") is not unique
        longest = max(firms, key=len)
        if all(longest.startswith(f) for f in firms):
            cands = [r for r in cands if _firm_key(r.get("firm")) == longest]
        else:
            return None, cands, "The email could be about several firms."
    if len(cands) == 1:
        return cands[0], cands, "Matched the sender and firm."
    words = {w for w in text_norm.split() if len(w) >= 4 and w not in _GENERIC}
    keep = []
    for r in cands:
        rw = {w for w in firm_limits.norm(f"{r.get('title', '')} {r.get('desk', '')}").split() if len(w) >= 4 and w not in _GENERIC}
        if rw and rw <= words | rw and rw & words:
            keep.append(r)
    if len(keep) == 1:
        return keep[0], cands, "Matched the firm and the role."
    return None, keep or cands, "You applied to this firm more than once and the email doesn't say which job."


# --- ledger -----------------------------------------------------------------------------------------------------
def _empty():
    return {"seen": [], "auto": {}, "suggestions": [], "no_auto": []}


def load(folder):
    try:
        data = json.loads((Path(folder) / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    out = _empty()
    if isinstance(data.get("seen"), list):
        out["seen"] = [str(x) for x in data["seen"]][-SEEN_MAX:]
    if isinstance(data.get("auto"), dict):
        out["auto"] = {k: v for k, v in data["auto"].items() if isinstance(v, dict)}
    if isinstance(data.get("suggestions"), list):
        out["suggestions"] = [s for s in data["suggestions"] if isinstance(s, dict) and s.get("id")]
    if isinstance(data.get("no_auto"), list):
        out["no_auto"] = [str(x) for x in data["no_auto"]]
    return out


def _save(folder, data):
    data["seen"] = data["seen"][-SEEN_MAX:]
    if len(data["auto"]) > AUTO_MAX:
        keep = sorted(data["auto"].items(), key=lambda kv: kv[1].get("at", ""))[-AUTO_MAX:]
        data["auto"] = dict(keep)
    data["suggestions"] = data["suggestions"][:SUGGEST_MAX]
    data["no_auto"] = data["no_auto"][-AUTO_MAX:]
    folder = Path(folder)
    fd, tmp = tempfile.mkstemp(prefix=".inbox_outcomes.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, folder / NAME)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _hash(*parts):
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def _now():
    return datetime.now().isoformat(timespec="seconds")


# --- process ----------------------------------------------------------------------------------------------------
def _cands(rows):
    return [{"url": r.get("url", ""), "firm": r.get("firm", ""), "title": r.get("title", "")} for r in rows[:5]]


def _may_auto(prefs_on, kind, cur, led_auto, url, no_auto):
    """(allowed, reason). Pure ledger rule: blank, or the value HandsOff itself set; never a downgrade."""
    if not prefs_on:
        return False, "Automatic outcomes are off."
    if kind not in job_labels.OUTCOMES or kind == "offer":
        return False, "This kind is always your call."
    if url in no_auto:
        return False, "You undid an automatic change for this job."
    mine = led_auto.get(url, {}).get("outcome")
    if mine and mine != cur:  # HandsOff set it once and the person changed (or cleared) it since
        return False, "You set this outcome yourself."
    if cur == "":
        return True, ""
    if mine != cur:
        return False, "You set this outcome yourself."
    if cur == "rejected":
        return False, "Already rejected."
    if kind == "rejected":
        return True, ""
    if LADDER.get(kind, 0) <= LADDER.get(cur, 99):
        return False, "Not later than the current outcome."
    return True, ""


def _no_change(kind, cur):
    """True when the email adds nothing: same value, or an earlier step on the ladder."""
    if kind == cur:
        return True
    return kind in LADDER and cur in LADDER and LADDER[kind] <= LADDER[cur]


def process(web, name, messages):
    """messages: (subject, body, sender, received, message_id). Returns {"auto": n, "suggested": m}."""
    import prefs
    folder = web.folder(name)
    on = bool(prefs.load(folder).get("inbox_auto", True))
    rows = web.load_rows(web.tracker_file(name))
    auto_n = sug_n = 0
    with LOCK:
        led = load(folder)
        seen = set(led["seen"])
        for msg in messages:
            subject, body, sender, received = (str(x or "") for x in msg[:4])
            mid = str(msg[4]) if len(msg) > 4 and msg[4] else _hash(subject, received, sender)
            if mid in seen:
                continue
            seen.add(mid)
            led["seen"].append(mid)
            c = classify(subject, body, sender, received)
            kind = c["kind"]
            if not kind:
                continue
            row, cands, why = match({"subject": subject, "body": body, "sender": sender, "kind": kind}, rows, web.DATA_ROOT)
            url = row.get("url", "") if row else ""
            firm = (row or (cands[0] if cands else {})).get("firm", "") if (row or cands) else ""
            if row and kind == "assessment" and c["due"]:
                try:
                    assessment_dates.add(folder, {"url": url, "firm": row.get("firm", ""), "vendor": c["vendor"] or "Online assessment",
                                                  "due": c["due"], "source": "email"})
                except ValueError:
                    pass
            if kind == "received":
                if row and (row.get("status") or "") in RECEIVED_OK:
                    sug_n += _suggest(led, mid, row, cands, kind, c, "They confirmed they received your application.", received)
                elif not row and cands:
                    sug_n += _suggest(led, mid, None, cands, kind, c, why, received, firm_hint=firm)
                continue
            if not row:
                if cands:
                    sug_n += _suggest(led, mid, None, cands, kind, c, why, received, firm_hint=firm or _display(sender))
                continue
            cur = (row.get("outcome") or "").strip()
            if kind in job_labels.OUTCOMES and _no_change(kind, cur) and kind != "rejected":
                continue
            if kind == "rejected" and cur == "rejected":
                continue
            ok, reason = _may_auto(on, kind, cur, led["auto"], url, led["no_auto"])
            if ok and c["strength"] == "strong":
                try:
                    interviewing_set = False
                    iv = None
                    if kind in ("first_round", "superday") and not (row.get("interviewing") or "").strip():
                        iv, interviewing_set = True, True
                    web.annotate(name, url, interviewing=iv, outcome=kind, if_outcome=cur)
                except ValueError as exc:
                    why_not = ("You set this outcome yourself." if type(exc).__name__ == "OutcomeChanged"
                               else "The job could not be updated.")
                    sug_n += _suggest(led, mid, row, cands, kind, c, why_not, received)
                    continue
                prior_auto = led["auto"].get(url)
                led["auto"][url] = {"id": _hash(url, mid), "outcome": kind, "prior": cur, "prior_auto": prior_auto,
                                    "interviewing_set": interviewing_set, "at": _now(), "message_id": mid,
                                    "firm": row.get("firm", ""), "kind": kind}
                row["outcome"] = kind
                if interviewing_set:
                    row["interviewing"] = "yes"
                auto_n += 1
                continue
            if not ok and reason == "Not later than the current outcome.":
                continue
            if not ok and reason == "Already rejected.":
                continue
            if ok and c["strength"] != "strong":
                reason = "The email wasn't clear enough to set it by itself."
            sug_n += _suggest(led, mid, row, cands, kind, c, reason or why, received)
        _save(folder, led)
    return {"auto": auto_n, "suggested": sug_n}


def _display(sender):
    return _SENDER_TAIL.sub("", str(sender).split("<")[0].strip().strip('"')).strip()


def _suggest(led, mid, row, cands, kind, c, reason, received, firm_hint=""):
    url = row.get("url", "") if row else ""
    sid = _hash("s", mid, kind)
    if any(s["id"] == sid for s in led["suggestions"]):
        return 0
    led["suggestions"].insert(0, {
        "id": sid, "url": url, "firm": (row or {}).get("firm") or firm_hint or "", "kind": kind, "vendor": c.get("vendor", ""),
        "due": c.get("due", ""), "reason": str(reason)[:200], "received": str(received)[:40],
        "candidates": [] if row else _cands(cands)})
    return 1


# --- routes -----------------------------------------------------------------------------------------------------
def _recent(auto):
    cut = (datetime.now() - timedelta(days=RECENT_DAYS)).isoformat(timespec="seconds")
    out = [{"url": u, **{k: v for k, v in e.items() if k != "prior_auto"}} for u, e in auto.items() if e.get("at", "") >= cut]
    return sorted(out, key=lambda e: e.get("at", ""), reverse=True)


def handle_get(web, name, args):
    led = load(web.folder(name))
    return {"auto_recent": _recent(led["auto"]), "suggestions": led["suggestions"],
            "auto_urls": {u: e.get("at", "") for u, e in led["auto"].items()}, "can_scan": _can_scan(web, name)}


def _can_scan(web, name):
    """An inbox is connected (Gmail / Outlook token, or an app password for the IMAP fallback)."""
    try:
        import email_integration
        if any(email_integration._load_token(name, p) for p in email_integration._SCOPES):
            return True
    except Exception:
        pass
    try:
        return imap_available(web, name)
    except Exception:
        return False


def handle_post(web, name, args):
    import webext
    action = str((args or {}).get("action") or "")
    item_id = str((args or {}).get("id") or "")
    if action not in ("apply", "dismiss", "undo"):
        raise ValueError("Choose apply, dismiss or undo.")
    folder = web.folder(name)
    with LOCK:
        led = load(folder)
        if action == "undo":
            url = next((u for u, e in led["auto"].items() if e.get("id") == item_id), None)
            if not url:
                raise KeyError("That change is no longer in the list.")
            e = led["auto"][url]
            rows = web.load_rows(web.tracker_file(name))
            row = next((r for r in rows if r.get("url") == url), None)
            if not row:
                raise ValueError("That job isn't in the tracker.")
            if (row.get("outcome") or "") != e.get("outcome"):
                led["auto"].pop(url, None)  # changed since: it is the person's value now, leave it
                _save(folder, led)
                raise webext.Conflict("You changed this outcome yourself since, so HandsOff left it alone.")
            iv = False if e.get("interviewing_set") and (row.get("interviewing") or "") == "yes" else None
            try:
                web.annotate(name, url, interviewing=iv, outcome=e.get("prior") or "", if_outcome=e.get("outcome") or "")
            except getattr(web, "OutcomeChanged", ()) as exc:
                led["auto"].pop(url, None)
                _save(folder, led)
                raise webext.Conflict("You changed this outcome yourself since, so HandsOff left it alone.") from exc
            if e.get("prior_auto"):
                led["auto"][url] = e["prior_auto"]
            else:
                led["auto"].pop(url, None)
            if url not in led["no_auto"]:
                led["no_auto"].append(url)
            _save(folder, led)
            return handle_get(web, name, {})
        sug = next((s for s in led["suggestions"] if s["id"] == item_id), None)
        if not sug:
            raise KeyError("That suggestion is no longer in the list.")
        if action == "apply":
            url = sug.get("url") or str((args or {}).get("url") or "")
            if not url or (not sug.get("url") and url not in [c.get("url") for c in sug.get("candidates", [])]):
                raise ValueError("Pick which job this email is about.")
            kind = sug["kind"]
            if kind == "received":
                if web.active(name):
                    raise webext.Conflict("A run is going. Change statuses after it ends.")
                web.set_status(name, url, "submitted", None)
            else:
                rows = web.load_rows(web.tracker_file(name))
                row = next((r for r in rows if r.get("url") == url), None)
                iv = True if kind in ("first_round", "superday") and row and not (row.get("interviewing") or "").strip() else None
                web.annotate(name, url, interviewing=iv, outcome=kind)
                led["auto"].pop(url, None)  # now the person's own value: HandsOff never overwrites it
        led["suggestions"] = [s for s in led["suggestions"] if s["id"] != item_id]
        _save(folder, led)
    return handle_get(web, name, {})


# --- IMAP fallback ----------------------------------------------------------------------------------------------
def _secret(web, name, key):
    try:
        import secret_store
        v = secret_store.get(name, key)
        if v:
            return v
    except Exception:
        pass
    try:
        for line in (web.folder(name) / "secrets.env").read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(key + "="):
                return line.split("=", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return ""


def imap_available(web, name):
    return bool(_secret(web, name, "EMAIL_APP_PASSWORD") and (_secret(web, name, "EMAIL_ADDRESS") or _profile_email(web, name)))


def _profile_email(web, name):
    try:
        import yaml
        return str((yaml.safe_load((web.folder(name) / "profile.yaml").read_text(encoding="utf-8")) or {}).get("email") or "")
    except Exception:
        return ""


def imap_messages(web, name, days=30, limit=100):
    """Read-only: INBOX opened readonly, BODY.PEEK[] so nothing is marked read. Credentials are never logged."""
    import codes
    pw = _secret(web, name, "EMAIL_APP_PASSWORD").replace(" ", "")
    user = _secret(web, name, "EMAIL_ADDRESS") or _profile_email(web, name)
    host = _secret(web, name, "EMAIL_IMAP_HOST") or "imap.gmail.com"
    if not (pw and user):
        return []
    out = []
    M = imaplib.IMAP4_SSL(host)
    try:
        M.login(user, pw)
        M.select("INBOX", readonly=True)
        day = (date.today() - timedelta(days=max(1, min(int(days), 90)))).strftime("%d-%b-%Y")
        _, data = M.search(None, f"(SINCE {day})")
        for i in reversed((data[0] or b"").split()[-limit:]):
            _, msg = M.fetch(i, "(BODY.PEEK[])")
            m = email.message_from_bytes(msg[0][1])
            mid = (m.get("Message-ID") or "").strip() or "imap:" + _hash(codes._subject(m), m.get("Date", ""))
            out.append((codes._subject(m), codes._body(m)[:12000], m.get("From", ""), m.get("Date", ""), mid))
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return out

"""Local, read-only Gmail and Microsoft Graph email extraction.

OAuth credentials are profile-scoped in the OS credential store. Message bodies are
used only while scanning; only a short source excerpt and deterministic suggestion
are retained for the user's review.
"""
import base64
import datetime as dt
import hashlib
import html
import json
import os
import re
import secrets
import threading
import urllib.parse
from pathlib import Path

import requests

import dedupe

_PENDING = {}
_LOCK = threading.Lock()
# Public OAuth client ID for the shared HandsOff Google Cloud project. This is
# intentionally shipped with the app; users still authorize their own inbox.
_DEFAULT_GOOGLE_CLIENT_ID = "210675998337-eva32lhh58elcoh2ct76aqdcomanhgoo.apps.googleusercontent.com"
_SCOPES = {
    "gmail": "https://www.googleapis.com/auth/gmail.readonly",
    "outlook": "offline_access https://graph.microsoft.com/Mail.Read",
}
_KINDS = [("interview", re.compile(r"\b(interview invitation|interview scheduled|interview confirmed|interview on|phone screen|onsite interview|screening interview|schedule.{0,30}interview|invite.{0,30}interview)\b", re.I)),
          ("deadline", re.compile(r"\b(deadline|apply by|due date|submit by)\b", re.I)),
          ("follow-up", re.compile(r"\b(follow.?up|following up|checking in|update on your application)\b", re.I)),
          ("request", re.compile(r"\b(please send|please provide|requested materials|submit (your )?(resume|transcript|portfolio))\b", re.I))]
_JOB_HINT = re.compile(r"\b(application|applicant|career|candidate|recruit|job|position|role|intern|interview|hiring)\b", re.I)
_DATE = re.compile(r"\b(?:Mon(?:day)?|Tue(?:sday)?|Wed(?:nesday)?|Thu(?:rsday)?|Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?[,]?\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2}(?:,\s*\d{4})?(?:\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:AM|PM)?\s*(?:ET|EST|EDT|CT|CST|CDT|MT|MST|MDT|PT|PST|PDT|UTC|GMT))?", re.I)
_TZ = re.compile(r"\b(ET|EST|EDT|CT|CST|CDT|MT|MST|MDT|PT|PST|PDT|UTC|GMT)\b", re.I)
_STRIP = re.compile(r"<[^>]+>")
_GMAIL_TESTING_DAYS = 7


def _client(provider, name=None, folder=None):
    env = os.environ.get("HANDSOFF_GOOGLE_CLIENT_ID" if provider == "gmail" else "HANDSOFF_MICROSOFT_CLIENT_ID", "").strip()
    if env:
        return env
    if provider == "gmail":
        return _DEFAULT_GOOGLE_CLIENT_ID
    if folder is None:
        return ""
    try:
        return json.loads((folder / "email_oauth.json").read_text(encoding="utf-8")).get(provider, "")
    except (OSError, ValueError):
        return ""


def _keyring():
    try:
        import keyring
        return keyring
    except ImportError:
        raise ValueError("Secure token storage is unavailable. Install requirements.txt, including keyring, then restart HandsOff.")


def _key(name, provider):
    return f"handsoff:{name}:{provider}"


def _load_token(name, provider):
    try: raw = _keyring().get_password("HandsOff Email", _key(name, provider))
    except Exception as exc: raise ValueError("HandsOff could not read the operating system credential store. Unlock it and try again.") from exc
    return json.loads(raw) if raw else None


def _save_token(name, provider, token):
    try: _keyring().set_password("HandsOff Email", _key(name, provider), json.dumps(token))
    except Exception as exc: raise ValueError("HandsOff could not save the token in the operating system credential store.") from exc


def _token_age(token, provider, now=None):
    """Return the public connection-age fields without exposing token contents."""
    connected = bool(token)
    age_days = None
    expires_in_days = None
    if connected and provider == "gmail":
        connected_at = token.get("connected_at")
        try:
            age = max(0.0, (float(now if now is not None else dt.datetime.now().timestamp()) - float(connected_at)) / 86400)
        except (TypeError, ValueError, OverflowError):
            age = None
        if age is not None:
            age_days = int(age)
            expires_in_days = max(0, int(_GMAIL_TESTING_DAYS - age + .999999))
        if token.get("refresh_failed_at"):
            expires_in_days = 0
    return {"connected": connected, "age_days": age_days, "expires_in_days": expires_in_days}


def token_age(web, name):
    """Connection age for Doctor; values contain no credential data."""
    return _token_age(_load_token(name, "gmail"), "gmail")


def _provider_status(name, provider, folder):
    token = _load_token(name, provider)
    return {"connected": bool(token), "configured": bool(_client(provider, name, folder)),
            **_token_age(token, provider)}


def _delete_token(name, provider):
    try:
        _keyring().delete_password("HandsOff Email", _key(name, provider))
    except Exception:
        pass


def status(web, name, args):
    folder = web.folder(name)
    return {"providers": {p: _provider_status(name, p, folder) for p in _SCOPES},
            "suggestions": _read_queue(web, name)}


def configure(web, name, args):
    provider = args.get("provider")
    client_id = str(args.get("client_id", "")).strip()
    if provider not in _SCOPES or len(client_id) > 300 or (client_id and not re.fullmatch(r"[A-Za-z0-9._~-]+", client_id)):
        raise ValueError("Enter a valid OAuth client ID for Gmail or Outlook.")
    if provider == "gmail" and client_id and not client_id.endswith(".apps.googleusercontent.com"):
        raise ValueError("That doesn't look like a Google OAuth client ID. Copy the Client ID ending in .apps.googleusercontent.com, not the client secret.")
    if provider == "outlook" and client_id and not re.fullmatch(r"[0-9a-fA-F-]{36}", client_id):
        raise ValueError("That doesn't look like a Microsoft application (client) ID. Copy the 36-character ID, not a client secret.")
    path = web.folder(name) / "email_oauth.json"
    try: config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): config = {}
    if client_id: config[provider] = client_id
    else: config.pop(provider, None)
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    try: path.chmod(0o600)
    except OSError: pass
    folder = web.folder(name)
    return {"providers": {p: _provider_status(name, p, folder) for p in _SCOPES},
            "suggestions": _read_queue(web, name)}


def connect(web, name, args):
    provider = args.get("provider")
    if provider not in _SCOPES:
        raise ValueError("Choose Gmail or Outlook.")
    client = _client(provider, name, web.folder(name))
    if not client:
        variable = "HANDSOFF_GOOGLE_CLIENT_ID" if provider == "gmail" else "HANDSOFF_MICROSOFT_CLIENT_ID"
        raise ValueError(f"Set {variable} to an OAuth client ID for a localhost desktop app, then restart HandsOff.")
    port = int(os.environ.get("HANDSOFF_PORT", "8765"))
    # Google installed-app OAuth only supports a loopback IP URI, with no callback path.
    redirect = (f"http://127.0.0.1:{port}" if provider == "gmail" else
                f"http://127.0.0.1:{port}/oauth/email/callback")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(__import__("hashlib").sha256(verifier.encode()).digest()).decode().rstrip("=")
    with _LOCK:
        _PENDING[state] = {"name": name, "provider": provider, "client_id": client,
                           "verifier": verifier, "redirect": redirect,
                           "expires": dt.datetime.now().timestamp() + 600}
    if provider == "gmail":
        endpoint = "https://accounts.google.com/o/oauth2/v2/auth"
        params = {"client_id": client, "redirect_uri": redirect, "response_type": "code", "scope": _SCOPES[provider],
                  "access_type": "offline", "prompt": "select_account", "state": state, "code_challenge": challenge,
                  "code_challenge_method": "S256"}
    else:
        endpoint = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
        params = {"client_id": client, "redirect_uri": redirect, "response_type": "code", "response_mode": "query",
                  "scope": _SCOPES[provider], "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    return {"url": endpoint + "?" + urllib.parse.urlencode(params), "redirect_uri": redirect}


def callback(query):
    state = (query.get("state") or [""])[0]
    with _LOCK:
        flow = _PENDING.pop(state, None)
    if not flow or flow["expires"] < dt.datetime.now().timestamp():
        return "Email connection expired or could not be verified. Return to HandsOff and try again.", 400
    if (query.get("error") or [""])[0]:
        return "Email provider authorization was cancelled. You can close this tab.", 400
    code = (query.get("code") or [""])[0]
    provider = flow["provider"]
    provider_label = "Google" if provider == "gmail" else "Microsoft"
    endpoint = ("https://oauth2.googleapis.com/token" if provider == "gmail" else
                "https://login.microsoftonline.com/common/oauth2/v2.0/token")
    data = {"client_id": flow["client_id"], "code": code, "code_verifier": flow["verifier"],
            "redirect_uri": flow["redirect"], "grant_type": "authorization_code"}
    client_secret = os.environ.get("HANDSOFF_GOOGLE_CLIENT_SECRET", "").strip() if provider == "gmail" else ""
    if client_secret:
        data["client_secret"] = client_secret
    try:
        resp = requests.post(endpoint, data=data, timeout=20)
    except requests.RequestException:
        return "HandsOff could not reach the email provider to finish authorization. Return to the app and try again.", 400
    if not resp.ok:
        try:
            payload = resp.json()
            error = str(payload.get("error", ""))
            description = str(payload.get("error_description", ""))
        except (ValueError, AttributeError):
            error, description = "", ""
        # Only expose a short sanitized description; never surface the raw
        # response body, which can contain details about the one-time code.
        safe_error = error if re.fullmatch(r"[a-zA-Z0-9_]{1,48}", error) else "authorization_error"
        safe_detail = re.sub(r"https?://\S+", "[url]", description)
        safe_detail = re.sub(r"(?i)\b(?:4/[a-zA-Z0-9_-]{16,}|ya29\.[a-zA-Z0-9_-]+|1//[a-zA-Z0-9_-]+)\b", "[redacted]", safe_detail)
        safe_detail = re.sub(r"(?i)\b(code_verifier|code|token|secret)(?:\s+is)?\s*[:=]\s*\S+", r"\1=[redacted]", safe_detail)
        safe_detail = re.sub(r"[^a-zA-Z0-9 .,;:_()/\[\]-]", " ", safe_detail)
        safe_detail = re.sub(r"\s+", " ", safe_detail).strip()[:180] or "provider details withheld"
        print(f"[email-oauth] {provider} token exchange: HTTP {getattr(resp, 'status_code', '?')}, {safe_error}; {safe_detail}", flush=True)
        if provider == "gmail" and "client_secret is missing" in description.lower():
            return "This copy of HandsOff was built without the Gmail Desktop OAuth client secret. Install the latest Mac beta or, for a source run, set HANDSOFF_GOOGLE_CLIENT_SECRET. Each person still approves read-only access to their own inbox.", 400
        return f"{provider_label} could not finish authorization ({safe_error}: {safe_detail}). Return to HandsOff and try again.", 400
    try:
        token = resp.json()
        token["client_id"] = flow["client_id"]
        token["expires_at"] = dt.datetime.now().timestamp() + int(token.get("expires_in", 3600))
        # A new authorization starts a new seven-day Testing-mode window.
        token["connected_at"] = dt.datetime.now().timestamp()
        token.pop("refresh_failed_at", None)
        _save_token(flow["name"], provider, token)
    except Exception:
        return f"{provider_label} authorized HandsOff, but it could not save the token in the operating system credential store. Unlock Keychain and try again.", 400
    return "Email connected to HandsOff. You can close this tab and return to the app.", 200


def disconnect(web, name, args):
    provider = args.get("provider")
    if provider not in _SCOPES:
        raise ValueError("Unknown email provider.")
    _delete_token(name, provider)
    return {"ok": True}


def _access(name, provider):
    token = _load_token(name, provider)
    if not token:
        raise ValueError("Connect this email provider first.")
    if token.get("expires_at", 0) < dt.datetime.now().timestamp() + 60:
        endpoint = ("https://oauth2.googleapis.com/token" if provider == "gmail" else
                    "https://login.microsoftonline.com/common/oauth2/v2.0/token")
        data = {"client_id": token.get("client_id"), "refresh_token": token.get("refresh_token"), "grant_type": "refresh_token"}
        if not data["refresh_token"]:
            _delete_token(name, provider)
            raise ValueError("Email access expired. Reconnect this provider.")
        try:
            result = requests.post(endpoint, data=data, timeout=20); result.raise_for_status()
            connected_at = token.get("connected_at")
            fresh = result.json(); token.update(fresh)
            if connected_at is not None:
                token["connected_at"] = connected_at
            token["expires_at"] = dt.datetime.now().timestamp() + int(fresh.get("expires_in", 3600))
            # Refreshing must not restart the consent-age window.
            token.pop("refresh_failed_at", None)
            _save_token(name, provider, token)
        except Exception:
            token["refresh_failed_at"] = dt.datetime.now().timestamp()
            try:
                _save_token(name, provider, token)
            except Exception:
                pass
            raise ValueError("Could not refresh email access. Reconnect this provider.")
    return token["access_token"]


def _plain(value):
    return re.sub(r"\s+", " ", html.unescape(_STRIP.sub(" ", value or ""))).strip()


def _calendar_invite(body):
    """Read the useful fields from an iCalendar VEVENT embedded in a message."""
    if not body or "BEGIN:VEVENT" not in body.upper():
        return None
    unfolded = re.sub(r"\r?\n[ \t]", "", body.replace("\r", ""))
    lines = unfolded.splitlines()
    in_event = False
    props = {}
    method = ""
    for line in lines:
        upper = line.upper()
        if upper.startswith("METHOD:"):
            method = line.split(":", 1)[1].strip().upper()
        elif upper == "BEGIN:VEVENT":
            in_event = True
        elif upper == "END:VEVENT" and in_event:
            break
        elif in_event and ":" in line:
            lhs, value = line.split(":", 1)
            key, *params = lhs.split(";")
            if key.upper() in {"SUMMARY", "DESCRIPTION", "DTSTART", "UID"}:
                props[key.upper()] = (value, params)
    if not in_event or not props.get("DTSTART"):
        return None

    def unescape_ics(value):
        return (value.replace("\\n", " ").replace("\\N", " ")
                .replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip())

    summary = unescape_ics(props.get("SUMMARY", ("", []))[0])
    description = unescape_ics(props.get("DESCRIPTION", ("", []))[0])
    raw_start, params = props["DTSTART"]
    tzid = next((p.split("=", 1)[1] for p in params if p.upper().startswith("TZID=")), "")
    value_type = next((p.split("=", 1)[1].upper() for p in params if p.upper().startswith("VALUE=")), "")
    when, timezone = "", ""
    try:
        if value_type == "DATE" or re.fullmatch(r"\d{8}", raw_start):
            start = dt.datetime.strptime(raw_start, "%Y%m%d")
            when = f"{start.strftime('%B')} {start.day}, {start.year}"
        else:
            utc = raw_start.endswith("Z")
            raw = raw_start[:-1] if utc else raw_start
            fmt = "%Y%m%dT%H%M%S" if len(raw) == 15 else "%Y%m%dT%H%M"
            start = dt.datetime.strptime(raw, fmt)
            when = f"{start.strftime('%B')} {start.day}, {start.year} at {start.strftime('%I:%M %p').lstrip('0')}"
            tz_names = {"America/New_York": "ET", "America/Toronto": "ET", "America/Chicago": "CT",
                        "America/Winnipeg": "CT", "America/Denver": "MT", "America/Edmonton": "MT",
                        "America/Los_Angeles": "PT", "America/Vancouver": "PT"}
            timezone = "UTC" if utc else tz_names.get(tzid, tzid)
    except ValueError:
        pass
    return {"summary": summary, "description": description, "when": when,
            "timezone": timezone, "request": method == "REQUEST",
            "uid": unescape_ics(props.get("UID", ("", []))[0])}


def _suggest(subject, body, sender, received, provider):
    calendar = _calendar_invite(body)
    event_text = " ".join((calendar or {}).get(k, "") for k in ("summary", "description"))
    text = _plain(" ".join((subject, body, event_text)))
    if not _JOB_HINT.search(text):
        return None
    message_context = re.sub(r"(?is)BEGIN:VCALENDAR.*?END:VCALENDAR", " ", body or "")
    invite_context = _plain(subject + " " + message_context)
    explicit_interview = re.search(r"\b(interview|phone screen|screening|candidate interview|recruiter screen)\b", event_text, re.I)
    career_appointment = (re.search(r"\b(career|recruit(?:er|ing)|job|application|candidate|internship|hiring)\b", invite_context, re.I)
                         and re.search(r"\b(appointment|check.?in|meeting|call|interview|screen|chat)\b", event_text + " " + invite_context, re.I))
    calendar_interview = bool(calendar and calendar.get("request") and (explicit_interview or career_appointment))
    kind = "interview" if calendar_interview else next((label for label, rx in _KINDS if rx.search(text)), None)
    if not kind:
        return None
    # Company names are taken from an explicit sender domain or a short subject prefix.
    domain = re.search(r"@([A-Za-z0-9.-]+)", sender or "")
    company = domain.group(1).split(".")[0].replace("careers", "").replace("talent", "") if domain else ""
    company = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", company).title()
    event_company = re.match(r"^([A-Z][A-Z0-9&]{3,10})\b", (calendar or {}).get("summary", "")) if calendar_interview else None
    if event_company:
        company = event_company.group(1)
    prefix = re.match(r"^([A-Z][A-Za-z0-9& .'-]{2,40})\s+(?:[-:|])", subject or "")
    if prefix and not re.search(r"\b(interview|invitation|application|update|reminder|follow.?up|thank you|next steps)\b", prefix.group(1), re.I):
        company = prefix.group(1).strip()
    elif "-" in (subject or ""):
        tail = subject.rsplit("-", 1)[-1].strip()
        if re.search(r"\b(Labs?|Technologies|Group|Partners|Bank|Capital|Inc\.?|LLC|University)\b", tail, re.I):
            company = tail
    role_m = re.search(r"(?:for|about|regarding) (?:the )?(.{3,70}?) (?:role|position|internship|application)\b", text, re.I)
    role = role_m.group(1).strip(" .:-") if role_m else ""
    date_m = _DATE.search(text)
    when = calendar.get("when") if calendar_interview and calendar.get("when") else (date_m.group(0) if date_m else "")
    timezone = calendar.get("timezone", "") if calendar_interview else ""
    if not timezone and date_m:
        zone_match = _TZ.search(date_m.group(0))
        timezone = zone_match.group(1).upper() if zone_match else ""
    source = (_plain("Calendar invitation: " + event_text) if calendar_interview else text)[:360]
    confidence = 0.92 if company and role and when else (0.88 if calendar_interview and when else
                 0.82 if company and (role or when) else 0.68)
    identity_source = (provider + "\0calendar\0" + calendar["uid"] if calendar_interview and calendar.get("uid")
                       else provider + "\0" + received + "\0" + subject)
    identity = hashlib.sha256(identity_source.encode()).hexdigest()[:24]
    return {"id": identity, "company": company, "role": role, "type": kind,
            "when": when, "timezone": timezone, "source": source, "confidence": confidence,
            "provider": provider, "received": received, "accepted": False}


def _gmail_messages(access, after):
    query = urllib.parse.urlencode({"q": f"after:{after} {{interview application recruiter hiring career internship deadline transcript portfolio invite invitation filename:ics}}", "maxResults": 100})
    response = requests.get("https://gmail.googleapis.com/gmail/v1/users/me/messages?" + query,
                            headers={"Authorization": f"Bearer {access}"}, timeout=30)
    response.raise_for_status()
    data = response.json()
    if "error" in data:
        raise ValueError("Gmail could not be scanned. Reconnect and check the Google OAuth app's Gmail read-only scope.")
    out = []
    for item in data.get("messages", [])[:100]:
        response = requests.get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{item['id']}",
                                params={"format": "full"}, headers={"Authorization": f"Bearer {access}"}, timeout=20)
        response.raise_for_status()
        msg = response.json()
        payload = msg.get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        body = _gmail_body(payload)
        attachments = _gmail_calendar_attachments(access, item["id"], payload)
        if attachments:
            body = (body + "\n" + "\n".join(attachments))[:24000]
        out.append((headers.get("subject", ""), body, headers.get("from", ""), headers.get("date", ""), item["id"]))
    return out


def _gmail_calendar_attachments(access, message_id, payload):
    """Fetch small iCalendar attachments only; message contents stay transient."""
    found = []
    headers = {"Authorization": f"Bearer {access}"}

    def visit(part):
        filename = part.get("filename", "")
        mime = part.get("mimeType", "").lower()
        is_calendar = filename.lower().endswith(".ics") or mime in {"text/calendar", "application/ics", "application/icalendar"}
        attachment_id = part.get("body", {}).get("attachmentId")
        if is_calendar and attachment_id:
            response = requests.get(
                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}/attachments/{attachment_id}",
                headers=headers, timeout=20)
            response.raise_for_status()
            encoded = response.json().get("data", "")
            if encoded:
                raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
                if len(raw) <= 150_000:
                    found.append(raw.decode("utf-8", "ignore")[:12000])
        for child in part.get("parts", []):
            visit(child)

    visit(payload)
    return found


def _gmail_body(part):
    chunks = []
    if part.get("mimeType", "").startswith("text/") and part.get("body", {}).get("data"):
        raw = part["body"]["data"]
        chunks.append(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", "ignore"))
    for child in part.get("parts", []):
        chunks.append(_gmail_body(child))
    return "\n".join(chunks)[:12000]


def _outlook_messages(access, after):
    url = "https://graph.microsoft.com/v1.0/me/messages"
    params = {"$filter": f"receivedDateTime ge {after.replace('/', '-')}T00:00:00Z", "$search": "application OR interview OR recruiter OR hiring OR career OR internship OR deadline OR follow-up OR transcript OR portfolio", "$select": "subject,body,from,receivedDateTime",
              "$top": "100", "$orderby": "receivedDateTime desc"}
    resp = requests.get(url, params=params, headers={"Authorization": f"Bearer {access}", "ConsistencyLevel": "eventual"}, timeout=30)
    if resp.status_code >= 400:
        raise ValueError("Outlook could not be scanned. Reconnect and check the Microsoft OAuth app's Mail.Read permission.")
    return [(m.get("subject", ""), m.get("body", {}).get("content", ""),
             m.get("from", {}).get("emailAddress", {}).get("address", ""), m.get("receivedDateTime", ""), m.get("id", ""))
            for m in resp.json().get("value", [])[:100]]


def _queue_path(web, name):
    return web.folder(name) / "email_suggestions.json"


def _read_queue(web, name):
    try:
        return json.loads(_queue_path(web, name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _write_queue(web, name, rows):
    path = _queue_path(web, name)
    path.write_text(json.dumps(rows[:200], ensure_ascii=False, indent=2), encoding="utf-8")
    try: path.chmod(0o600)
    except OSError: pass


def scan(web, name, args):
    days = max(1, min(int(args.get("days", 90)), 90))
    after = (dt.date.today() - dt.timedelta(days=days)).strftime("%Y/%m/%d")
    current = _read_queue(web, name); known = {x.get("id") for x in current}
    added = 0
    every = []
    connected = False
    for provider in _SCOPES:
        if not _load_token(name, provider):
            continue
        connected = True
        access = _access(name, provider)
        try:
            messages = _gmail_messages(access, after) if provider == "gmail" else _outlook_messages(access, after)
        except requests.RequestException:
            raise ValueError(f"Could not reach {provider} email. Check your connection and try again.")
        every.extend(messages)
        for msg in messages:
            subject, body, sender, received = msg[:4]
            row = _suggest(subject, body, sender, received, provider)
            if row and row["id"] not in known:
                current.insert(0, row); known.add(row["id"]); added += 1
    _write_queue(web, name, current)
    outcomes = {"auto": 0, "suggested": 0}
    try:  # M2: set outcomes from the same messages; never lets a problem here break the scan
        import inbox_outcomes
        if not connected and inbox_outcomes.imap_available(web, name):
            every = inbox_outcomes.imap_messages(web, name, days)  # read-only IMAP fallback (BODY.PEEK)
        if every:
            outcomes = inbox_outcomes.process(web, name, every)
    except Exception as exc:
        print(f"[inbox] outcomes skipped: {type(exc).__name__}", flush=True)
    return {"added": added, "suggestions": current, "outcomes": outcomes}


_ROLE_STOP = {"the", "and", "for", "of", "a", "an", "in", "at", "program", "role", "position"}
# Level words say what kind of job it is: never dropped, and both sides must agree on them.
_LEVEL = {"intern": "intern", "interns": "intern", "internship": "intern", "internships": "intern",
          "analyst": "analyst", "associate": "associate", "summer": "summer", "coop": "coop",
          "fellow": "fellow", "fulltime": "fulltime", "graduate": "graduate",
          "senior": "senior", "sr": "senior", "junior": "junior", "jr": "junior", "vp": "vp", "director": "director",
          "manager": "manager", "principal": "principal", "head": "head", "lead": "lead", "md": "md",
          "partner": "partner", "staff": "staff"}


def _levels(text):
    t = re.sub(r"\bco[\s-]?op\b", "coop", (text or "").lower())
    t = re.sub(r"\bfull[\s-]?time\b", "fulltime", t)
    t = re.sub(r"\bvice[\s-]+president\b", "vp", t)
    t = re.sub(r"\bmanaging[\s-]+director\b", "md", t)
    return {_LEVEL[w] for w in re.findall(r"[a-z]+", t) if w in _LEVEL}


def _role_fits(role, title):
    """True when every significant word of the role is in the title (or the plain titles are equal)."""
    if dedupe._plain(role) == dedupe._plain(title):
        return True
    if _levels(role) != _levels(title):
        return False
    words = [_LEVEL.get(w, w) for w in dedupe._plain(role).split() if w not in _ROLE_STOP]
    have = {_LEVEL.get(w, w) for w in dedupe._plain(title).split()}
    return bool(words) and all(w in have for w in words)


def _match_row(rows, company, role):
    """The one tracker row an email is about: same employer AND same role. Never the first row of the firm.
    Several fit: attached only when exactly one has the exact plain title; otherwise none.
    No role in the email: no row."""
    firm = dedupe.employer(company)
    if not firm or not (role or "").strip():
        return None
    same = [r for r in rows if dedupe.employer(r.get("firm")) == firm]
    fits = [r for r in same if _role_fits(role, r.get("title", ""))]
    if len(fits) > 1:
        fits = [r for r in fits if dedupe._plain(r.get("title")) == dedupe._plain(role)]
    return fits[0] if len(fits) == 1 else None


def review(web, name, args):
    rows = _read_queue(web, name)
    item = next((r for r in rows if r.get("id") == args.get("id")), None)
    if not item: raise ValueError("Suggestion is no longer available.")
    action = args.get("action")
    if action == "dismiss":
        rows.remove(item)
    elif action == "edit" or action == "accept":
        for key in ("company", "role", "type", "when"):
            if key in args: item[key] = str(args[key])[:160]
        if "when" in args:
            tz = _TZ.search(item["when"])
            item["timezone"] = tz.group(1).upper() if tz else ""
        if action == "accept":
            item["accepted"] = True
            item["confirmed_at"] = dt.datetime.now().isoformat(timespec="seconds")
            # Record a confirmed tracker event and annotate an existing matching job when present.
            event_file = web.folder(name) / "email_events.json"
            try: events = json.loads(event_file.read_text(encoding="utf-8"))
            except (OSError, ValueError): events = []
            events.append({k: item.get(k, "") for k in ("company", "role", "type", "when", "confirmed_at")})
            event_file.write_text(json.dumps(events[-500:], ensure_ascii=False, indent=2), encoding="utf-8")
            try: event_file.chmod(0o600)
            except OSError: pass
            tracker_path = web.tracker_file(name)
            tracker_rows = web.load_rows(tracker_path)
            row = _match_row(tracker_rows, item.get("company", ""), item.get("role", ""))
            if row is not None:
                if item["type"] == "interview": row["interviewing"] = "yes"
                note = f"Email {item['type']}: {item.get('when') or 'date not detected'}"
                row["my_notes"] = (row.get("my_notes", "") + (" | " if row.get("my_notes") else "") + note)[:2000]
            web.save_rows(tracker_rows, tracker_path, user_cols=True)
    else:
        raise ValueError("Choose accept, edit, or dismiss.")
    _write_queue(web, name, rows)
    return {"suggestions": rows}

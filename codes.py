"""Reads a verification code from the inbox (read-only: never sends, deletes, or marks anything as read).

Needs (set with export, never saved in a file):
  EMAIL_APP_PASSWORD   app password for the inbox (Gmail: myaccount.google.com/apppasswords)
Optional:
  EMAIL_ADDRESS        defaults to the email in profile.yaml
  EMAIL_IMAP_HOST      defaults to imap.gmail.com (Outlook/Hotmail: outlook.office365.com, Yahoo: imap.mail.yahoo.com)
"""
import email
import email.utils
import html
import imaplib
import os
import re
import time
from datetime import datetime
from email.header import decode_header

HINT = re.compile(r"code|verif|one.?time|passcode|confirm|security|sign.?in", re.I)
NEAR_CODE = re.compile(r"(?:code|passcode|pin|otp)\D{0,60}?\b(\d{4,8})\b", re.I)
SIX = re.compile(r"(?<![\d$.,/-])\b(\d{6})\b(?![\d,/-])")


def _subject(m):
    out = ""
    for part, enc in decode_header(m.get("Subject", "")):
        out += part.decode(enc or "utf-8", "ignore") if isinstance(part, bytes) else part
    return out


def _body(m):
    texts = []
    for part in (m.walk() if m.is_multipart() else [m]):
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            t = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "ignore")
        except Exception:
            continue
        if ctype == "text/html":
            t = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(style|script).*?</\1>", " ", t)))
        texts.append(t)
    return re.sub(r"\s+", " ", " ".join(texts))


def extract_code(text):
    m = NEAR_CODE.search(text)
    if m:
        return m.group(1)
    m = SIX.search(text)
    return m.group(1) if m else None


def fetch_code(since_ts, fallback_email=None, timeout=150):
    """Polls the inbox until a code email newer than since_ts shows up. Returns the code or None."""
    pw = (os.environ.get("EMAIL_APP_PASSWORD") or "").replace(" ", "")
    user = os.environ.get("EMAIL_ADDRESS") or fallback_email
    host = os.environ.get("EMAIL_IMAP_HOST", "imap.gmail.com")
    if not (pw and user):
        return None
    print("  waiting for the verification email...")
    end = time.time() + timeout
    while time.time() < end:
        try:
            M = imaplib.IMAP4_SSL(host)
            M.login(user, pw)
            M.select("INBOX", readonly=True)
            day = datetime.fromtimestamp(since_ts - 86400).strftime("%d-%b-%Y")
            _, data = M.search(None, f"(SINCE {day})")
            for i in reversed(data[0].split()[-25:]):
                _, msg = M.fetch(i, "(BODY.PEEK[])")
                m = email.message_from_bytes(msg[0][1])
                try:
                    sent = email.utils.parsedate_to_datetime(m["Date"]).timestamp()
                except Exception:
                    continue
                if sent < since_ts:
                    break  # older than this attempt; stop looking
                subj, body = _subject(m), _body(m)
                if not HINT.search(subj + " " + body[:2000]):
                    continue
                code = extract_code(subj + " " + body)
                if code:
                    M.logout()
                    print(f"  got code from: {subj[:60]}")
                    return code
            M.logout()
        except imaplib.IMAP4.error as e:
            print("  email login failed (check EMAIL_APP_PASSWORD / EMAIL_ADDRESS):", e)
            return None
        except Exception as e:
            print("  inbox check error:", str(e)[:100])
        time.sleep(8)
    return None

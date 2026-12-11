"""M0: recent headlines about a firm, for the interview prep page and "why this firm" drafts (M4).

headlines(data_root, firm, fetch=True) -> {"status": "found"|"none"|"offline", "items": [{title, source, date, url}]}
Source: Google News RSS search for the firm's name. Only the firm name is sent, nothing about the person. HTTPS only,
6 s timeout, 512 KB cap. Max 8 items from the last 60 days. Cache DATA_ROOT/firm-news.json shared by every
profile (hits 24 h, misses 6 h; "offline" is never cached). HANDSOFF_NO_NEWS=1 = no fetch (tests set it).
GET /api/firm-news?firm=NAME[&fetch=0]. Never imports paths.py.
"""
import json
import os
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

CACHE_NAME = "firm-news.json"
HIT_HOURS = 24
MISS_HOURS = 6
MAX_ITEMS = 8
DAYS = 60
TIMEOUT = 6
MAX_BYTES = 512 * 1024
AGENT = "HandsOff/1.0 (local job tracker; firm headlines)"
LOCK = threading.Lock()


def _url(firm):
    q = urllib.parse.urlencode({"q": f'"{firm}"', "hl": "en-US", "gl": "US", "ceid": "US:en"})
    return "https://news.google.com/rss/search?" + q


def _get(url):
    """The RSS bytes. Tests replace this. Raises OSError when the news can't be reached."""
    if not url.startswith("https://news.google.com/"):
        raise ValueError("not an allowed address")
    if os.environ.get("HANDSOFF_NO_NEWS") == "1":
        raise OSError("News lookups are off")
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/rss+xml, application/xml"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(MAX_BYTES + 1)
    except Exception as e:
        raise OSError(str(e)) from e
    if len(data) > MAX_BYTES:
        raise OSError("reply too big")
    return data


def parse(xml_bytes, now=None):
    """Items from an RSS document, newest first, last 60 days only. Raises ValueError when it isn't RSS."""
    now = now or datetime.now(timezone.utc)
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise ValueError("not RSS") from e
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not title or not link.startswith("https://"):
            continue
        try:
            when = parsedate_to_datetime((it.findtext("pubDate") or "").strip())
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if now - when > timedelta(days=DAYS) or when > now + timedelta(days=1):
            continue
        source = (it.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):  # Google appends the outlet to the title
            title = title[: -len(source) - 3].rstrip()
        items.append((when, {"title": title[:200], "source": source[:80], "date": when.date().isoformat(), "url": link}))
    items.sort(key=lambda x: x[0], reverse=True)
    return [i for _, i in items[:MAX_ITEMS]]


def _load(root):
    try:
        data = json.loads((Path(root) / CACHE_NAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _store(root, cache):
    root = Path(root)
    fd, tmp = tempfile.mkstemp(prefix=".firm-news.", dir=root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cache, fh)
        os.replace(tmp, root / CACHE_NAME)
    finally:
        Path(tmp).unlink(missing_ok=True)


def headlines(data_root, firm, fetch=True):
    firm = str(firm or "").split("|")[0].strip()
    if not firm:
        return {"status": "none", "items": []}
    key = firm.casefold()
    now = time.time()
    with LOCK:
        hit = _load(data_root).get(key)
        if isinstance(hit, dict):
            ttl = (HIT_HOURS if hit.get("items") else MISS_HOURS) * 3600
            if now - float(hit.get("at") or 0) < ttl:
                return {"status": "found" if hit.get("items") else "none", "items": hit.get("items") or []}
    if not fetch:
        return {"status": "none", "items": []}
    try:
        items = parse(_get(_url(firm)))
    except (OSError, ValueError):
        return {"status": "offline", "items": []}
    with LOCK:
        cache = _load(data_root)
        cache[key] = {"at": now, "items": items}
        try:
            _store(data_root, cache)
        except OSError:
            pass
    return {"status": "found" if items else "none", "items": items}


def handle_get(web, name, args):
    firm = (args.get("firm") or [""])[0].strip()
    if not firm or len(firm) > 200:
        raise ValueError("Which firm?")
    return headlines(web.DATA_ROOT, firm, fetch=(args.get("fetch") or ["1"])[0] != "0")

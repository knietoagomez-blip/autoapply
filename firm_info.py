"""T16 / T13: a short description of each firm, and its official website, from Wikipedia.

GET /api/firm-info?firm=NAME[&fetch=0] -> {firm, about, source: "you" | "wikipedia" | "", page, website, status}
  status: "found" (a company page), "none" (looked, no company page), "unknown" (not looked up yet, fetch=0),
  "offline" (Wikipedia couldn't be reached; nothing cached, so the next view tries again).
POST /api/firm-info {firm, about} saves the person's own description ("" = back to Wikipedia's).

How a page is found (only the firm's name is sent; nothing about the person):
  1. Wikipedia's page summary for the name, then "<name> (company)", then the top results of a Wikipedia search
     for "<name> company". Disambiguation pages are skipped, and a page counts only when it reads as a company
     (its short description or first sentence names a bank, firm, company, fund...; people, places, films,
     songs and the like are refused).
  2. The official website is Wikidata's "official website" (P856) of that page's item.
HTTPS only, to en.wikipedia.org and www.wikidata.org, 6 s timeout, 512 KB cap per reply.
HANDSOFF_NO_WIKIPEDIA=1 turns every lookup off (the test helpers set it, so tests never reach the network).

Cache: DATA_ROOT/firm-info.json, shared by every profile (like logo-cache/): found pages kept 60 days, misses
14 days. The person's own descriptions: profiles/<name>/firm_about.json (0600), which always win.
logos.py asks `website()` for the firm's site when firm_domains.yaml doesn't list it (only while Firm logos is on).
Never imports paths.py.
"""
import json
import os
import re
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import firm_limits

CACHE_NAME = "firm-info.json"
ABOUT_NAME = "firm_about.json"
HIT_DAYS = 60
MISS_DAYS = 14
TIMEOUT = 6
MAX_BYTES = 512 * 1024
MAX_ABOUT = 2000
AGENT = "HandsOff/1.0 (local job tracker; firm descriptions)"
WIKI = "https://en.wikipedia.org"
WIKIDATA = "https://www.wikidata.org"
LOCK = threading.Lock()

COMPANY = re.compile(
    r"\b(compan(y|ies)|bank(s|ing)?|firm|financial|finance|investment|investments|asset manag\w*|private equity|"
    r"venture capital|hedge fund|fund|holding|conglomerate|corporation|multinational|brokerage|broker-dealer|"
    r"insur\w+|consult\w*|partnership|capital|services|advisory|trading|exchange|lender|lending|credit|"
    r"technology|software|manufacturer|retailer|enterprise|organi[sz]ation|business|subsidiary|group)\b", re.I)
NOT_COMPANY = re.compile(
    r"\b(born|died|people|person|actor|actress|singer|rapper|politician|footballer|player|musician|album|film|"
    r"song|novel|book|band|surname|given name|family name|city|town|village|county|river|mountain|island|"
    r"species|genus|episode|character|disambiguation|television series|tv series|video game)\b", re.I)


# ---------- fetching ----------

def _get_json(url):
    """GET one HTTPS JSON reply. Tests replace this. None for 404; raises OSError for network trouble."""
    if not url.startswith(("https://en.wikipedia.org/", "https://www.wikidata.org/")):
        raise ValueError("not an allowed address")
    if os.environ.get("HANDSOFF_NO_WIKIPEDIA") == "1":  # tests, or a person who wants no lookups
        raise OSError("Wikipedia lookups are off")
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise OSError(f"HTTP {e.code}") from e
    if len(data) > MAX_BYTES:
        raise OSError("reply too big")
    return json.loads(data.decode("utf-8"))


def _summary(title):
    t = urllib.parse.quote(title.replace(" ", "_"), safe="")
    return _get_json(f"{WIKI}/api/rest_v1/page/summary/{t}?redirect=true")


def _search(name):
    q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": f"{name} company", "srlimit": 3,
                                "srnamespace": 0, "format": "json"})
    j = _get_json(f"{WIKI}/w/api.php?{q}") or {}
    return [h.get("title") for h in (j.get("query") or {}).get("search") or [] if isinstance(h, dict) and h.get("title")]


def is_company(s, name):
    """Does this page summary read as the firm's company page?"""
    if not isinstance(s, dict) or s.get("type") != "standard":
        return False  # disambiguation, missing, or another kind of page
    desc = str(s.get("description") or "")
    first = str(s.get("extract") or "").split(". ")[0]
    if NOT_COMPANY.search(desc) or (not desc and NOT_COMPANY.search(first)):
        return False
    if not (COMPANY.search(desc) or COMPANY.search(first)):
        return False
    # the page must be about this name: the title or the first sentence carries the firm's main word
    want = [w for w in firm_limits.norm(name).split() if len(w) > 2] or firm_limits.norm(name).split()
    hay = firm_limits.norm(str(s.get("title") or "") + " " + first)
    return bool(want) and want[0] in hay.split()


def _website(qid):
    if not qid or not re.fullmatch(r"Q\d+", str(qid)):
        return ""
    j = _get_json(f"{WIKIDATA}/wiki/Special:EntityData/{qid}.json") or {}
    claims = ((j.get("entities") or {}).get(qid) or {}).get("claims") or {}
    for c in claims.get("P856") or []:
        try:
            v = c["mainsnak"]["datavalue"]["value"]
        except (KeyError, TypeError):
            continue
        if isinstance(v, str) and v.startswith(("https://", "http://")) and c.get("rank") != "deprecated":
            return v
    return ""


def lookup(name):
    """{title, description, extract, page, website} for the firm's company page, or None when there is none.
    Raises OSError when Wikipedia couldn't be reached (so nothing is cached)."""
    name = str(name or "").split("|")[0].strip()
    if not name:
        return None
    tried = set()
    for title in [name, f"{name} (company)"] + _search(name):
        if title.casefold() in tried:
            continue
        tried.add(title.casefold())
        s = _summary(title)
        if is_company(s, name):
            extract = str(s.get("extract") or "").strip()
            return {"title": str(s.get("title") or title), "description": str(s.get("description") or ""),
                    "extract": extract[:MAX_ABOUT], "page": ((s.get("content_urls") or {}).get("desktop") or {}).get("page") or "",
                    "website": _website(s.get("wikibase_item"))}
    return None


# ---------- cache and the person's own text ----------

def _read(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, data, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.stem + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def key(firm):
    return firm_limits.norm(str(firm or "").split("|")[0])


def cached(data_root, firm):
    """The cached entry when still fresh: {"found": bool, ...}; None when there is none (or it is stale)."""
    e = _read(Path(data_root) / CACHE_NAME).get(key(firm))
    if not isinstance(e, dict) or not isinstance(e.get("at"), (int, float)):
        return None
    days = HIT_DAYS if e.get("found") else MISS_DAYS
    return e if time.time() - e["at"] < days * 86400 else None


_busy = {}


def info(data_root, firm, fetch=True):
    """Cached or fresh lookup. None = not known (fetch=False, or Wikipedia not reachable)."""
    k = key(firm)
    if not k:
        return None
    hit = cached(data_root, firm)
    if hit or not fetch:
        return hit
    with LOCK:
        ev = _busy.get(k)
        mine = ev is None
        if mine:
            ev = _busy[k] = threading.Event()
    if not mine:  # the same firm is being looked up for another request: wait for it
        ev.wait(3 * TIMEOUT)
        return cached(data_root, firm)
    try:
        try:
            got = lookup(firm)
        except (OSError, ValueError):
            return None
        entry = {"found": bool(got), "at": time.time(), **(got or {})}
        with LOCK:
            path = Path(data_root) / CACHE_NAME
            data = _read(path)
            data[k] = entry
            _write(path, data, 0o644)
        return entry
    finally:
        with LOCK:
            _busy.pop(k, None)
        ev.set()


def website(data_root, firm, fetch=True):
    e = info(data_root, firm, fetch)
    return (e or {}).get("website") or ""


def own(folder):
    data = _read(Path(folder) / ABOUT_NAME)
    return {k: v for k, v in data.items() if isinstance(v, str)}


def save_own(folder, firm, about):
    k = key(firm)
    if not k:
        raise ValueError("Which firm?")
    if not isinstance(about, str):
        raise ValueError("The description must be text.")
    about = about.strip()
    if len(about) > MAX_ABOUT:
        raise ValueError(f"Keep the description under {MAX_ABOUT} characters.")
    with LOCK:
        data = own(folder)
        if about:
            data[k] = about
        else:
            data.pop(k, None)
        _write(Path(folder) / ABOUT_NAME, data)


# ---------- routes ----------

def _reply(web, name, firm, fetch):
    mine = own(web.folder(name)).get(key(firm), "")
    e = info(web.DATA_ROOT, firm, fetch)
    status = ("offline" if fetch else "unknown") if e is None else "found" if e.get("found") else "none"
    wiki = (e or {}).get("extract", "") if status == "found" else ""
    return {"firm": firm, "about": mine or wiki, "source": "you" if mine else "wikipedia" if wiki else "",
            "wikipedia": wiki, "page": (e or {}).get("page", "") if status == "found" else "",
            "website": (e or {}).get("website", "") if status == "found" else "", "status": status}


def handle_get(web, name, args):
    firm = (args.get("firm") or [""])[0].strip()
    if not key(firm) or len(firm) > 200:
        raise ValueError("Which firm?")
    return _reply(web, name, firm, (args.get("fetch") or ["1"])[0] != "0")


def handle_post(web, name, args):
    firm = str(args.get("firm") or "").strip()
    if len(firm) > 200:
        raise ValueError("Which firm?")
    save_own(web.folder(name), firm, args.get("about"))
    return _reply(web, name, firm, False)

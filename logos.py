"""T38: firm logos for the web app (GET /api/logo?firm=NAME).

Monograms are drawn by the page and never touch the network. This module only runs when the user turns
on "Firm logos" in Settings. Privacy rules (docs/plans/visual-qol-plan.md section 7):
  - Icons come only from the firm's own website, never a logo or favicon service. Which website: firm_domains.yaml,
    else the official website Wikipedia / Wikidata lists (firm_info.py; only the firm's name is sent), else the
    posting's own host when it isn't a job board.
  - HTTPS only. Every redirect hop stays HTTPS and on the same registrable domain (or its www.).
  - No cookies, no Referer, nothing about the person. 5 s timeout, 256 KB cap.
  - The type is decided by the file's first bytes. SVG is refused (it can carry script).
  - A host that resolves to a private, loopback or link-local address is refused.
Icons are cached in the user's data folder (or the repo root in a source checkout).
"""
import hashlib
import html
import http.client
import ipaddress
import os
import re
import socket
import ssl
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, urljoin

import yaml

import firm_info
import firm_limits
import webext

HERE = Path(__file__).resolve().parent
# The release bundle is replaceable. Keep icons with the user's data when the
# launcher supplies HANDSOFF_DATA_DIR; source checkouts still use the repo root.
CACHE = Path(os.environ.get("HANDSOFF_DATA_DIR", HERE)).expanduser().resolve() / "logo-cache"
DOMAINS_FILE = HERE / "firm_domains.yaml"

TIMEOUT = 5
MAX_BYTES = 256 * 1024
MAX_REDIRECTS = 3
HIT_DAYS = 30
MISS_DAYS = 7
CACHE_CAP = 20 * 1024 * 1024
PATHS = ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/favicon.ico")
LINK_ICON = re.compile(r"<link\b[^>]*>", re.I)
AGENT = "HandsOff/1.0"
_SLOTS = threading.BoundedSemaphore(4)  # at most 4 downloads at once

# Job boards and applicant systems: a posting URL on one of these says nothing about the firm's own site.
BOARD_LABELS = {
    "linkedin", "indeed", "glassdoor", "ziprecruiter", "joinhandshake", "handshake", "simplyhired",
    "myworkdayjobs", "myworkdaysite", "myworkday", "workday", "greenhouse", "grnh", "lever", "icims",
    "taleo", "oraclecloud", "successfactors", "sapsf", "smartrecruiters", "jobvite", "workable",
    "ashbyhq", "phenompeople", "brassring", "ultipro", "ukg", "adp", "paylocity", "eightfold",
    "avature", "recsolu", "rippling", "tal", "talentbrew", "jibe", "bamboohr", "breezy", "dayforcehcm",
    "workforcenow", "hirevue", "kenexa", "taleonet", "yello", "talentview", "applytojob", "recruitee",
    "teamtailor", "jazzhr", "icims-hosted", "cornerstoneondemand", "csod",
}
SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac", "edu"}

_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\x00\x00\x01\x00", "ico", "image/x-icon"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (b"GIF87a", "gif", "image/gif"),
    (b"GIF89a", "gif", "image/gif"),
)
TYPES = {ext: ctype for _, ext, ctype in _MAGIC} | {"webp": "image/webp"}


# ---------- which website ----------

def registrable(host):
    """example.com for www.example.com; example.co.uk for jobs.example.co.uk. None for an IP or a bare name."""
    host = (host or "").strip(".").lower()
    labels = host.split(".")
    if len(labels) < 2 or not all(labels) or not all(c.isalnum() or c == "-" for c in host.replace(".", "")):
        return None
    if host.replace(".", "").isdigit():
        return None  # an IPv4 address
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_board(domain):
    """Is this domain a job board or applicant system rather than the firm's own site?"""
    first = (domain or "").split(".")[0]
    return first in BOARD_LABELS


def curated():
    """{normalized firm name: domain} from firm_domains.yaml. Missing or unreadable file = no entries."""
    try:
        raw = yaml.safe_load(DOMAINS_FILE.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    out = {}
    for firm, dom in (raw.items() if isinstance(raw, dict) else ()):
        d = registrable(str(dom).strip().lower())
        if d and not is_board(d) and firm_limits.norm(firm):
            out[firm_limits.norm(firm)] = d
    return out


def domain_for(firm, url="", table=None):
    """The firm's own website: the curated list first, else the posting URL's host unless it is a board."""
    f = firm_limits.norm(firm)
    table = curated() if table is None else table
    best = ""
    for k in table:
        if (f == k or f.startswith(k + " ")) and len(k) > len(best):
            best = k
    if best:
        return table[best]
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    d = registrable(parts.hostname)
    return d if d and not is_board(d) else None


# ---------- downloading ----------

def _resolve(host):
    """The public IP addresses of host. Raises ValueError if any address is private, loopback or link-local."""
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as e:
        raise ValueError(f"cannot resolve {host}") from e
    ips = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise ValueError(f"{host} is not a public address")
        ips.append(str(ip))
    if not ips:
        raise ValueError(f"cannot resolve {host}")
    return ips


class _Pinned(http.client.HTTPSConnection):
    """Connects to the address we already checked (so DNS can't change it), verifying the certificate for the host."""

    def __init__(self, host, ip):
        super().__init__(host, 443, timeout=TIMEOUT, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, 443), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _connect(host, ip):
    """A connection to host at ip. Tests replace this with one to a local stub server."""
    return _Pinned(host, ip)


def _same_site(host, domain):
    """Is host the firm's registrable domain or a name under it (www., careers., ...)?"""
    return registrable(host) == registrable(domain)


def sniff(data):
    """(extension, content type) from the file's first bytes, or None. SVG and anything unknown is refused."""
    for magic, ext, ctype in _MAGIC:
        if data.startswith(magic):
            return ext, ctype
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def _get(domain, path, deadline, page=False):
    """One icon from domain: (data, ext) or None. Follows at most 3 redirects, all HTTPS, same site.
    page=True reads the home page instead and returns (html bytes, "html")."""
    host, target = domain, path
    for _ in range(MAX_REDIRECTS + 1):
        if time.monotonic() > deadline:
            return None
        ip = _resolve(host)[0]
        conn = _connect(host, ip)
        try:
            conn.request("GET", target, headers={"Host": host, "User-Agent": AGENT, "Accept": "text/html" if page else "image/*",
                                                 "Accept-Encoding": "identity", "Connection": "close"})
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                loc = urljoin(f"https://{host}{target}", resp.getheader("Location") or "")
                parts = urlsplit(loc)
                if parts.scheme != "https" or not _same_site(parts.hostname, domain) or parts.port not in (None, 443):
                    return None
                host, target = parts.hostname, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                continue
            if resp.status != 200:
                return None
            data = b""
            while len(data) <= MAX_BYTES:
                chunk = resp.read(16384)
                if not chunk:
                    break
                data += chunk
                if time.monotonic() > deadline:
                    return None
            if page:
                return (data[:MAX_BYTES], "html") if data else None
            if not data or len(data) > MAX_BYTES:
                return None
            kind = sniff(data)
            return (data, kind[0]) if kind else None
        finally:
            conn.close()
    return None


def page_icons(text, domain):
    """Icon paths the home page names in <link rel="apple-touch-icon" | "icon">, biggest first, same site only."""
    found = []
    for tag in LINK_ICON.findall(text):
        attrs = {k.lower(): html.unescape(v) for k, _, v in re.findall(r'([\w-]+)\s*=\s*(["\'])(.*?)\2', tag)}
        rel = attrs.get("rel", "").lower().split()
        if not ({"icon", "apple-touch-icon", "apple-touch-icon-precomposed"} & set(rel)) or not attrs.get("href"):
            continue
        if "svg" in attrs.get("type", "") or attrs["href"].lower().split("?")[0].endswith(".svg"):
            continue
        parts = urlsplit(urljoin(f"https://{domain}/", attrs["href"]))
        if parts.scheme != "https" or not _same_site(parts.hostname, domain) or parts.port not in (None, 443):
            continue
        size = max([int(n) for n in re.findall(r"(\d+)x\d+", attrs.get("sizes", ""))] or [180 if "apple-touch-icon" in " ".join(rel) else 32])
        found.append((size, parts.hostname, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")))
    found.sort(key=lambda x: -x[0])
    return [(h, p) for _, h, p in found[:4]]


def download(domain):
    """The firm's icon from its own site: (data, ext), or None when it has none we accept.
    Tries the usual icon paths on the site and on www., then the icons its home page names."""
    deadline = time.monotonic() + 4 * TIMEOUT
    hosts = [domain] + ([f"www.{domain}"] if not domain.startswith("www.") else [])
    seen = set()

    def first(tries):
        for host, path in tries:
            if (host, path) in seen or time.monotonic() > deadline:
                continue
            seen.add((host, path))
            try:
                got = _get(host, path, deadline) if _same_site(host, domain) else None
            except (OSError, ValueError, http.client.HTTPException):
                got = None
            if got:
                return got
        return None

    got = first([(h, p) for p in PATHS[:2] for h in hosts])
    if got:
        return got
    for h in hosts:
        try:
            page = _get(h, "/", deadline, page=True)
        except (OSError, ValueError, http.client.HTTPException):
            page = None
        if page:
            got = first(page_icons(page[0].decode("utf-8", "replace"), h))
            if got:
                return got
            break
    return first([(h, PATHS[2]) for h in hosts])


# ---------- cache ----------

def _key(domain):
    return hashlib.sha1(domain.encode()).hexdigest()


def cached(domain, cache_dir=None):
    """('hit', data, ext) | ('miss',) | None (nothing fresh cached)."""
    cache_dir = Path(cache_dir) if cache_dir is not None else CACHE
    key, now = _key(domain), time.time()
    for ext in TYPES:
        f = cache_dir / f"{key}.{ext}"
        try:
            if now - f.stat().st_mtime < HIT_DAYS * 86400:
                return ("hit", f.read_bytes(), ext)
        except OSError:
            pass
    try:
        if now - (cache_dir / f"{key}.miss").stat().st_mtime < MISS_DAYS * 86400:
            return ("miss",)
    except OSError:
        pass
    return None


def _store(domain, got, cache_dir=None):
    cache_dir = Path(cache_dir) if cache_dir is not None else CACHE
    key = _key(domain)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        for old in cache_dir.glob(f"{key}.*"):
            old.unlink(missing_ok=True)
        f = cache_dir / (f"{key}.{got[1]}" if got else f"{key}.miss")
        tmp = f.with_name(f.name + f".{threading.get_ident()}.tmp")
        tmp.write_bytes(got[0] if got else b"")
        tmp.replace(f)
        _prune(cache_dir)
    except OSError:
        pass  # a cache we can't write only costs a repeat download


def _prune(cache_dir=None):
    cache_dir = Path(cache_dir) if cache_dir is not None else CACHE
    files = sorted((p for p in cache_dir.iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    while files and total > CACHE_CAP:
        p = files.pop(0)
        total -= p.stat().st_size
        p.unlink(missing_ok=True)


def icon(domain, fetch=True, cache_dir=None):
    """(data, ext) for the firm's icon, or None. fetch=False answers from the cache only."""
    got = cached(domain, cache_dir)
    if got:
        return (got[1], got[2]) if got[0] == "hit" else None
    if not fetch:
        return None
    with _SLOTS:
        got = cached(domain, cache_dir)  # another request may have just finished the same firm
        if got:
            return (got[1], got[2]) if got[0] == "hit" else None
        found = download(domain)
        _store(domain, found, cache_dir)
        return found


# ---------- the route ----------

_urls = {}  # person -> (tracker mtime, {firm: first posting url that isn't a board})


def _posting_urls(web, name):
    try:
        f = web.tracker_file(name)
        mtime = f.stat().st_mtime if f.exists() else 0
        hit = _urls.get(name)
        if hit and hit[0] == mtime:
            return hit[1]
        by = {}
        for r in web.load_rows(f):
            by.setdefault(r.get("firm", ""), []).append(r.get("url", ""))
        _urls[name] = (mtime, by)
        return by
    except Exception:  # an unreadable tracker just means no posting hint
        return {}


def handle(web, name, args):
    firm = (args.get("firm") or [""])[0].strip()
    if not firm or len(firm) > 200:
        raise ValueError("Which firm?")
    fetch = (args.get("fetch") or ["1"])[0] != "0"
    table = curated()
    domain = domain_for(firm, "", table)
    if not domain:  # T13: the official website Wikipedia / Wikidata lists (firm_info.py, cached)
        try:
            site = firm_info.website(getattr(web, "DATA_ROOT", None) or CACHE.parent, firm, fetch)
        except Exception:
            site = ""
        d = registrable(urlsplit(site).hostname or "") if site else None
        domain = d if d and not is_board(d) else None
    if not domain:
        for u in _posting_urls(web, name).get(firm, []):
            domain = domain_for(firm, u, table)
            if domain:
                break
    if not domain:
        raise KeyError("No website for this firm")
    cache_dir = Path(getattr(web, "DATA_ROOT", None) or CACHE.parent) / "logo-cache"
    got = icon(domain, fetch, cache_dir=cache_dir)
    if not got:
        raise KeyError("No icon")
    return webext.Raw(got[0], TYPES[got[1]], {"Cache-Control": "private, max-age=86400",
                                              "X-Content-Type-Options": "nosniff"})

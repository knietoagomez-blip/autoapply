"""Check "Needs Verification" deadlines for Open / Opening soon programs against each program's official page.

  python verify_programs.py --profile NAME                  # newest program and internship CSV in profiles/NAME/programs/
  python verify_programs.py --profile NAME --file FILE.csv  # one file (repeat --file for more)
  options: --browser (headless, only for pages with almost no text), --only N (first N matching rows)

Writes NEW files only, next to the input, and never overwrites: <name>.verified-<time>.csv (only the
deadline cells of accepted rows differ) and verify-report-<time>.csv. It never touches programs.db or
tracker.csv and imports nothing: check the report, then run import_programs.py yourself.

A date is written only when it is next to deadline wording, the page writes its year, it is the page's
only deadline date, the page names the program, and it isn't past. Anything else is reported, not written.
Plain HTTPS GET with no cookies or logins. robots.txt is respected. No paid APIs or search engines.
"""
import argparse
import csv
import gzip
import http.client
import io
import re
import ssl
import sys
import time
import urllib.robotparser
import zlib
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import deadlines
import logos
import programs
from import_programs import ROOT, ROOT_NAME, pick_profile

AGENT = "HandsOffDeadlineCheck/1.0"
TIMEOUT = 20
MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 5
HOST_GAP = 3.0  # seconds between requests to one host
THIN = 500  # fewer characters of text than this = the page is probably drawn by JavaScript
SYSTEM_CERTS = "/etc/ssl/cert.pem"
NEVER = ("linkedin.com", "lnkd.in", "joinhandshake.com", "handshake.com")
STATUSES = ("open", "opening_soon")
LOGIN_PATH = re.compile(r"/(log[-_]?in|sign[-_]?in|sso|cas|saml2?|authorize|adfs)(/|\.|$)", re.I)
WALL = re.compile(r"captcha|verify (that )?you(['’]re| are) (a )?human|just a moment|access denied|"
                  r"checking your browser|enable javascript and cookies", re.I)
ROUNDS = re.compile(r"\b(priority|early|regular|final|first|second|third)[\s-]+(application\s+|decision\s+)?"
                    r"(deadline|round)\b|\bround\s*(1|2|3|one|two|three|i{1,3})\b|\bmultiple\s+(rounds|deadlines)\b", re.I)
ROLLING = re.compile(r"\brolling\b", re.I)
DEADLINE_WORD = re.compile(r"deadline|apply by|applications? (close|due|are due|open)|closing date", re.I)
NAME_FILLER = {"the", "a", "an", "of", "and", "for", "program", "programs"}
REPORT_COLUMNS = ["file", "row", "organization", "name", "url", "final_url", "method", "result", "date",
                  "sentence", "other_dates"]


class Stop(Exception):
    """This page can't or mustn't be read. The message is the report's result."""


# ---------- fetching ----------

def check_url(url, resolve):
    """(host, target, public ip) for an https address we're allowed to contact, else Stop."""
    try:
        s = urlsplit(url)
        host, port = (s.hostname or "").lower().rstrip("."), s.port
    except ValueError:
        raise Stop("refused: bad address")
    if s.scheme != "https" or not host:
        raise Stop("refused: not an https address")
    if port not in (None, 443) or s.username or s.password:
        raise Stop("refused: unusual port or a login in the address")
    if any(host == d or host.endswith("." + d) for d in NEVER):
        raise Stop("refused: LinkedIn and Handshake are never fetched")
    try:
        ips = resolve(host)
    except ValueError as e:
        raise Stop(f"refused: {e}")
    return host, (s.path or "/") + (f"?{s.query}" if s.query else ""), ips[0]


def unzip(data, encoding):
    """Servers sometimes compress even when asked not to. The size cap applies to the result too."""
    if encoding not in ("gzip", "deflate"):
        return data
    try:
        if encoding == "gzip":
            return gzip.GzipFile(fileobj=io.BytesIO(data)).read(MAX_BYTES + 1)
        return zlib.decompressobj().decompress(data, MAX_BYTES + 1)
    except (OSError, EOFError, zlib.error):
        raise Stop("fetch failed: unreadable compressed page")


def tls_context(system_certs=SYSTEM_CERTS):
    """Normal certificate checking. A python.org install on a Mac can start with no trusted certificates at
    all (every site then fails), so in that case load the system's own list."""
    context = ssl.create_default_context()
    if not context.get_ca_certs() and Path(system_certs).is_file():
        context.load_verify_locations(cafile=system_certs)
    return context


class _Conn(logos._Pinned):
    """logos' connection to the already-checked address, with the context above."""

    def __init__(self, host, ip):
        super().__init__(host, ip)
        self._context, self.timeout = tls_context(), TIMEOUT


def send(host, target, ip, agent=AGENT, accept="text/html,text/plain"):
    """One GET to the checked address: (status, {lower-case header: value}, body). No cookies, no redirects."""
    conn = _Conn(host, ip)
    try:
        conn.request("GET", target, headers={"Host": host, "User-Agent": agent, "Accept": accept,
                                             "Accept-Encoding": "identity", "Connection": "close"})
        resp = conn.getresponse()
        head = {k.lower(): v for k, v in resp.getheaders()}
        body, end = b"", time.monotonic() + TIMEOUT
        while len(body) <= MAX_BYTES:
            chunk = resp.read(16384)
            if not chunk:
                break
            body += chunk
            if time.monotonic() > end:
                raise Stop("fetch failed: too slow")
        return resp.status, head, body
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Stop(f"fetch failed: {type(e).__name__}")
    finally:
        conn.close()


class Fetcher:
    def __init__(self, send=send, resolve=logos._resolve, sleep=time.sleep, clock=time.monotonic):
        self.send, self.resolve, self.sleep, self.clock = send, resolve, sleep, clock
        self.last, self.rules, self.agent = {}, {}, AGENT

    def _get(self, url):
        host, target, ip = check_url(url, self.resolve)
        rules = self.rules.get(host)
        asked = None if rules is None or isinstance(rules, str) else rules.crawl_delay(self.agent)  # a longer Crawl-delay wins
        wait = self.last[host] + max(HOST_GAP, float(asked or 0)) - self.clock() if host in self.last else 0
        if wait > 0:
            self.sleep(wait)
        try:
            return self.send(host, target, ip)
        finally:
            self.last[host] = self.clock()

    def _robots(self, host):
        """The host's robots.txt rules. Missing (404/410) = everything allowed. Unreadable = nothing is."""
        if host in self.rules:
            return self.rules[host]
        url, rules, why = f"https://{host}/robots.txt", None, "too many redirects"
        try:
            for _ in range(MAX_REDIRECTS + 1):
                status, head, body = self._get(url)
                if status in (301, 302, 303, 307, 308):
                    url = urljoin(url, head.get("location", ""))
                    continue
                rules = urllib.robotparser.RobotFileParser()
                if status == 200:
                    text = unzip(body, head.get("content-encoding", "")).decode("utf-8", "replace")
                    rules.parse(text.splitlines())
                elif status in (404, 410):
                    rules.parse([])
                else:
                    rules, why = None, f"HTTP {status}"
                break
        except Stop as e:
            rules, why = None, str(e)
        self.rules[host] = rules if rules is not None else why
        return self.rules[host]

    def allowed(self, url):
        """Stop unless robots.txt lets us read url."""
        host = check_url(url, self.resolve)[0]
        rules = self._robots(host)
        if isinstance(rules, str):
            raise Stop(f"blocked: robots.txt could not be read ({rules})")
        if not rules.can_fetch(self.agent, url):
            raise Stop("blocked: robots.txt disallows this page")

    def page(self, url, kinds=("html",)):
        """(final url, html). Every redirect hop is checked like the first address."""
        for _ in range(MAX_REDIRECTS + 1):
            if LOGIN_PATH.search(urlsplit(url).path):
                raise Stop("blocked: login page")
            self.allowed(url)
            status, head, body = self._get(url)
            if status in (301, 302, 303, 307, 308):
                url = urljoin(url, head.get("location", ""))
                continue
            if status in (401, 403, 429):
                raise Stop(f"blocked: HTTP {status}")
            if status != 200:
                raise Stop(f"fetch failed: HTTP {status}")
            ctype = head.get("content-type", "").lower()
            if not any(k in ctype for k in kinds):
                raise Stop("fetch failed: not a web page" if kinds == ("html",) else "fetch failed: wrong kind of file")
            body = unzip(body, head.get("content-encoding", ""))
            if len(body) > MAX_BYTES:
                raise Stop("fetch failed: page over 2 MB (a partial page could hide a second date)")
            m = re.search(r"charset=([\w-]+)", ctype)
            try:
                return url, body.decode(m.group(1) if m else "utf-8", "replace")
            except LookupError:
                return url, body.decode("utf-8", "replace")
        raise Stop("fetch failed: too many redirects")


def render(url, fetcher, fulfil=None):
    """(final url, html) after headless JavaScript, in a fresh browser. GET requests only; no clicks, no typing.
    fulfil(url) -> html lets tests serve made-up pages without the network."""
    from playwright.sync_api import Error, sync_playwright
    seen = {}

    def route(r):
        req = r.request
        if req.method != "GET" or req.resource_type in ("image", "media", "font"):
            return r.abort()
        u = urlsplit(req.url)
        key = (u.scheme, u.netloc)
        if key not in seen:
            try:
                check_url(req.url, fetcher.resolve)
                seen[key] = True
            except Stop:
                seen[key] = False
        if not seen[key]:
            return r.abort()
        if fulfil:
            return r.fulfill(status=200, content_type="text/html", body=fulfil(req.url))
        return r.continue_()

    fetcher.allowed(url)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(accept_downloads=False, service_workers="block", user_agent=AGENT)
            context.route("**/*", route)
            page = context.new_page()
            try:
                resp = page.goto(url, wait_until="load", timeout=TIMEOUT * 1000)
                page.wait_for_timeout(2500)
                if resp is not None and resp.status in (401, 403, 429):
                    raise Stop(f"blocked: HTTP {resp.status}")
                final, html = page.url, page.content()
            except Error as e:
                raise Stop(f"fetch failed in browser: {str(e).splitlines()[0][:80]}")
        finally:
            browser.close()
    if LOGIN_PATH.search(urlsplit(final).path):
        raise Stop("blocked: login page")
    if final != url:
        fetcher.allowed(final)
    return final, html


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg"}
    BLOCK = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skipping, self.password = [], 0, False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skipping += 1
        elif tag == "input" and (dict(attrs).get("type") or "").lower() == "password":
            self.password = True
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skipping:
            self.skipping -= 1
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(data)


def page_text(html):
    """(visible text on one line, has a password box)."""
    p = _Text()
    p.feed(html)
    p.close()
    return re.sub(r"\s+", " ", "".join(p.parts)).strip(), p.password


def check_wall(text, password):
    if len(text) < 1500 and password:
        raise Stop("blocked: login wall")
    if len(text) < 1500 and WALL.search(text):
        raise Stop("blocked: CAPTCHA or bot check")


# ---------- reading dates ----------

def _quote(text, start, end):
    left = max((text.rfind(c, 0, start) for c in (". ", "! ", "? ")), default=-1)
    left = max(left + 2 if left >= 0 else 0, start - 150)
    stops = [i for i in (text.find(c, end) for c in (". ", "! ", "? ")) if i >= 0]
    right = min(min(stops) + 1 if stops else len(text), end + 150)
    return text[left:right].strip()


def _year_written(chunk, start):
    """Does the date found at chunk[start] carry a four-digit year? (deadlines fills a missing one in.)"""
    for rx in deadlines._DATES:
        for m in rx.finditer(chunk):
            if m.start() == start:
                y = m.groupdict().get("y")
                if y and len(y) == 4:
                    return True
    return False


def candidates(text, today):
    """Every date right after deadline wording, past ones included: [{date, year_written, sentence}].
    Same wording, distance and trap rules as deadlines.find_close_date."""
    out = []
    for t in deadlines.TRIGGER.finditer(text):
        chunk = text[t.end():t.end() + deadlines.WINDOW]
        hit = deadlines._first_date(chunk, today)
        if not hit:
            continue
        start, d = hit
        between = chunk[:start]
        if start > deadlines.GAP or deadlines.TRAP.search(between) or re.search(r"[.!?;]\s", between.replace(".,", "")):
            continue
        out.append({"date": d, "year_written": _year_written(chunk, start),
                    "sentence": _quote(text, t.start(), t.end() + start + 18)})
    return out


def names_program(text, name):
    """Every telling word of the program's name is on the page. The organization's name alone isn't enough:
    its own site always has it, so another program's date would pass."""
    short = re.sub(r"\([^)]*\)", " ", name)
    words = [w for w in re.findall(r"[a-z0-9]+", short.lower()) if w not in NAME_FILLER and not re.fullmatch(r"20\d\d", w)]
    have = set(re.findall(r"[a-z0-9]+", text.lower()))
    return bool(words) and all(w in have for w in words)


def judge(text, name, today):
    """{result, date (only when accepted or past), sentence, other_dates}."""
    found = candidates(text, today)
    out = {"result": "", "date": "", "sentence": "", "other_dates": ""}
    if not found:
        near = [_quote(text, m.start(), m.end() + 60) for m in list(DEADLINE_WORD.finditer(text))[:2]]
        out["sentence"] = " | ".join(near)
        out["result"] = "rolling mentioned, no date" if ROLLING.search(text) else "no deadline date found"
        return out
    # A date without a year was given one by guesswork: only its month and day count.
    written = sorted({c["date"] for c in found if c["year_written"]})
    loose = {(c["date"].month, c["date"].day) for c in found if not c["year_written"]}
    loose -= {(d.month, d.day) for d in written}
    labels = [d.isoformat() for d in written] + [f"{m:02d}-{d:02d} (no year)" for m, d in sorted(loose)]
    out["sentence"] = " | ".join(dict.fromkeys(c["sentence"] for c in found))[:600]
    if len(labels) > 1:
        out.update(result="more than one deadline date", other_dates=", ".join(labels))
        return out
    if not written:
        out.update(result="date has no year on the page", other_dates=labels[0])
        return out
    d = written[0]
    out["date"] = d.isoformat()
    if d < today:
        out["result"] = "possibly closed (date is past)"
    elif d > today + timedelta(days=400):
        out["result"] = "date is more than 400 days away"
    elif ROUNDS.search(text):
        out["result"] = "page mentions several rounds"
    elif ROLLING.search(text):
        out["result"] = "page also says rolling"
    elif not names_program(text, name):
        out["result"] = "program name not on page"
    elif deadlines.find_close_date(text, today=today) not in (d.isoformat(), ""):
        out["result"] = "dates disagree"
    else:
        out["result"] = "accepted"
    return out


def check_one(rec, fetcher, today, browser=False, renderer=render):
    """The report fields for one program row."""
    out = {"final_url": "", "method": "http", "result": "", "date": "", "sentence": "", "other_dates": ""}
    try:
        final, html = fetcher.page(rec["url"])
        out["final_url"] = final
        text, password = page_text(html)
        check_wall(text, password)
        if len(text) < THIN:
            if not browser:
                raise Stop("almost no text without JavaScript (try --browser)")
            out["method"] = "browser"
            final, html = renderer(final, fetcher)
            out["final_url"] = final
            text, password = page_text(html)
            check_wall(text, password)
        out.update(judge(text, rec["name"], today))
    except Stop as e:
        out["result"] = str(e)
    return out


# ---------- files ----------

def is_output(path):
    return ".verified-" in path.name or path.name.startswith("verify-report-")


def newest_files(folder):
    """The newest program CSV and the newest internship CSV (our own outputs don't count)."""
    best = {}
    for p in sorted(Path(folder).glob("*.csv"), key=lambda p: (p.stat().st_mtime, p.name)):
        if is_output(p):
            continue
        try:
            programs.read_csv(p)
        except (programs.HeaderError, UnicodeDecodeError, OSError):
            continue
        best[programs.guess_kind(p.name)] = p
    return [best[k] for k in programs.KINDS if k in best]


def targets(path):
    """[(row number, record)] for Open / Opening soon rows whose deadline is Needs Verification."""
    _, lines = programs.read_csv(path)
    out = []
    for n, vals in lines:
        if len(vals) != len(programs.COLUMNS):
            continue
        rec = {c: v.strip() for c, v in zip(programs.COLUMNS, vals)}
        if rec["status"] in STATUSES and rec["deadline"] == "Needs Verification":
            out.append((n, rec))
    return out


def write_copy(source, dest, changes):
    """source with only the deadline cells in changes {row number: date} replaced. Refuses to overwrite."""
    raw = Path(source).read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    newline = "\r\n" if b"\r\n" in raw else "\n"
    with open(source, newline="", encoding="utf-8-sig") as fh:
        lines = list(csv.reader(fh))
    col = programs.COLUMNS.index("deadline")
    for n, value in changes.items():
        lines[n - 1][col] = value
    with open(dest, "x", newline="", encoding="utf-8-sig" if bom else "utf-8") as fh:
        csv.writer(fh, lineterminator=newline).writerows(lines)


def safe_cell(v):
    """Text from a web page must not run as a spreadsheet formula."""
    v = str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def write_report(dest, rows):
    with open(dest, "x", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=REPORT_COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({k: safe_cell(r.get(k, "")) for k in REPORT_COLUMNS})


def run(files, fetcher, today=None, browser=False, only=None, stamp=None, renderer=render, say=print):
    """(report rows, [paths written])."""
    today = today or date.today()
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    files = [Path(f) for f in files]
    todo = [(f, n, rec) for f in files for n, rec in targets(f)]
    todo = todo[:only] if only is not None else todo
    report_path = files[0].parent / f"verify-report-{stamp}.csv"
    copies = [f.with_name(f"{f.stem}.verified-{stamp}.csv") for f in files]
    for p in [report_path, *copies]:
        if p.exists():
            raise FileExistsError(f"{p} already exists; nothing was written")
    report, changes = [], {f: {} for f in files}
    for i, (f, n, rec) in enumerate(todo, 1):
        got = check_one(rec, fetcher, today, browser=browser, renderer=renderer)
        say(f"{i}/{len(todo)} {rec['organization']} / {rec['name']}: {got['result']}"
            + (f" {got['date']}" if got["date"] else ""))
        report.append({"file": f.name, "row": n, "organization": rec["organization"], "name": rec["name"],
                       "url": rec["url"], **got})
        if got["result"] == "accepted":
            changes[f][n] = got["date"]
    written = []
    for f, dest in zip(files, copies):
        write_copy(f, dest, changes[f])
        written.append(dest)
    write_report(report_path, report)
    return report, written + [report_path]


def main(argv=None, fetcher=None):
    ap = argparse.ArgumentParser(description="Check Needs Verification program deadlines. Writes new files only.")
    ap.add_argument("--profile")
    ap.add_argument("--file", action="append", help="a programs CSV (default: the newest of each kind)")
    ap.add_argument("--browser", action="store_true", help="use a headless browser for pages with almost no text")
    ap.add_argument("--only", type=int, help="check only the first N matching rows")
    a = ap.parse_args(argv)
    if a.file:
        files = [Path(f) for f in a.file]
    else:
        name = pick_profile(a.profile)
        folder = ROOT / "programs" if name == ROOT_NAME else ROOT / "profiles" / name / "programs"
        files = newest_files(folder)
        if not files:
            print(f"No programs CSV in {folder}")
            return 2
    try:
        for f in files:
            programs.read_csv(f)
    except (programs.HeaderError, OSError, UnicodeDecodeError) as e:
        print(f"Can't read {f}: {e}")
        return 2
    print("Reading: " + ", ".join(f.name for f in files))
    report, written = run(files, fetcher or Fetcher(), browser=a.browser, only=a.only)
    accepted = sum(r["result"] == "accepted" for r in report)
    print(f"Checked {len(report)} rows, accepted {accepted} dates. Nothing was imported. New files:")
    for p in written:
        print(f"  {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

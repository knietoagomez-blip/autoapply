"""Reading scholarshipamerica.org: the sitemaps and one /scholarship/ page. No network and no database here.

parse_page() finds things by the page's class names, never by guessing from wording, and returns the
Scholarships CSV fields (all but cycle_year). A value the page doesn't state stays blank or
"Needs Verification". A page that doesn't have the expected parts raises Layout and is not queued.
"""
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlsplit

from convert_scholarships_v5 import award_range, award_type, need_based

HOST = "scholarshipamerica.org"
SITEMAPS = (f"https://{HOST}/scholarship-sitemap.xml", f"https://{HOST}/scholarship-sitemap2.xml")
PAGE_PATH = re.compile(r"/scholarship/[a-z0-9][a-z0-9_-]*/?")
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MAX_URLS = 5000
ORGANIZATION = "Scholarship America"  # the pages say it administers each program; the sponsor isn't marked up
LONG, SHORT = 6000, 1000
STATUS_WORDS = {"open": "open", "closed": "closed_monitor", "coming soon": "opening_soon",
                "opening soon": "opening_soon", "upcoming": "opening_soon"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]
DATE = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2}),\s*(\d{4})\b", re.I)


class Layout(ValueError):
    """The page or sitemap isn't shaped the way this reader knows."""


def page_url_ok(url):
    try:
        s = urlsplit(url)
        return bool(s.scheme == "https" and s.netloc == HOST and not s.query and not s.fragment
                    and PAGE_PATH.fullmatch(s.path))
    except ValueError:
        return False


# ---------- sitemaps ----------

def parse_sitemap(xml):
    """({page url: lastmod}, [addresses ignored because they aren't scholarship pages])."""
    if re.search(r"<!(DOCTYPE|ENTITY)", xml, re.I):
        raise Layout("sitemap has a DOCTYPE or entity, refused")
    try:
        root = ET.fromstring(xml.lstrip("﻿ \r\n\t").encode("utf-8"))
    except ET.ParseError:
        raise Layout("sitemap is not readable XML")
    if root.tag != NS + "urlset":
        raise Layout("not a sitemap of pages")
    pages, ignored = {}, []
    for node in root.findall(NS + "url"):
        loc = (node.findtext(NS + "loc") or "").strip()
        if page_url_ok(loc):
            pages[loc] = (node.findtext(NS + "lastmod") or "").strip()
        else:
            ignored.append(loc[:200])
        if len(pages) > MAX_URLS:
            raise Layout("sitemap is far larger than expected")
    if not pages:
        raise Layout("sitemap lists no scholarship pages")
    return pages, ignored


# ---------- a small page tree ----------

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP = {"script", "style", "noscript", "template", "svg"}
BLOCK = {"p", "div", "ul", "ol", "li", "br", "tr", "table", "section", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6"}
MAX_DEPTH = 150


class Node:
    def __init__(self, tag, attrs=()):
        self.tag, self.attrs, self.kids = tag, dict(attrs), []

    def has(self, cls):
        return cls in (self.attrs.get("class") or "").split()

    def walk(self):
        stack = [self]
        while stack:
            n = stack.pop()
            yield n
            stack.extend(k for k in reversed(n.kids) if isinstance(k, Node))

    def find_all(self, cls):
        return [n for n in self.walk() if n.has(cls)]

    def find(self, cls):
        return next(iter(self.find_all(cls)), None)


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        if tag in ("li", "p", "dt", "dd"):  # HTML lets these close themselves when the next one starts
            closers = {"li": {"li"}, "p": {"p"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}}[tag]
            if self.stack[-1].tag in closers:
                self.stack.pop()
        node = Node(tag, [(k, v or "") for k, v in attrs])
        self.stack[-1].kids.append(node)
        if tag not in VOID and len(self.stack) < MAX_DEPTH:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].kids.append(data)


def tree(html):
    p = _Tree()
    p.feed(html)
    p.close()
    return p.root


def clean(text):
    """Tidy lines of page text: one space between words, no empty lines or control characters."""
    text = unicodedata.normalize("NFC", text.replace("\xa0", " "))
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"\s+", " ", "".join(c for c in line if c in "\t " or unicodedata.category(c)[0] != "C")).strip()
        if line and line != "•":
            lines.append(line)
    return "\n".join(lines)


def text_of(node, without=()):
    """The node's visible text. List items start with a bullet; classes in `without` are left out."""
    if node is None:
        return ""
    out = []

    def add(n):  # the tree's depth is capped, so recursion is safe
        for k in n.kids:
            if isinstance(k, str):
                out.append(re.sub(r"\s+", " ", k))
                continue
            if k.tag in SKIP or any(k.has(c) for c in without):
                continue
            if k.tag in BLOCK:
                out.append("\n")
            if k.tag == "li" and "list-style-type" not in k.attrs.get("style", ""):
                out.append("• ")
            add(k)
            if k.tag in BLOCK:
                out.append("\n")

    add(node)
    return clean("".join(out))


def one_line(node, **kw):
    return " ".join(text_of(node, **kw).split())


def cut(text, limit):
    return text if len(text) <= limit else text[:limit].rstrip() + " [cut, see the page]"


def no_formula(text):
    """Text from a web page must not run as a spreadsheet formula after an export."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


# ---------- one page ----------

def _facts(root):
    """The "Scholarship Info" list: {label: value}."""
    out, label = {}, ""
    for box in root.find_all("scholarship-content__information"):
        for k in box.kids:
            if isinstance(k, Node) and k.tag == "dt":
                label = one_line(k).lower()
            elif isinstance(k, Node) and k.tag == "dd" and label:
                out[label] = one_line(k)
    return out


def read_dates(texts):
    """The distinct real dates written in these texts."""
    found = []
    for t in texts:
        for month, day, year in DATE.findall(t):
            try:
                d = date(int(year), MONTHS.index(month.lower()) + 1, int(day)).isoformat()
            except ValueError:
                continue
            if d not in found:
                found.append(d)
    return found


def renewable(text):
    no = bool(re.search(r"\b(non-?renewable|not renewable|not be renewed|one[- ]time (award|scholarship)s?)\b|"
                        r"\b(awards?|scholarships?) (is|are) (a )?one[- ]time\b", text, re.I))
    yes = bool(re.search(r"(?<!not )(?<!non)(?<!non-)\brenewable\b", text, re.I))
    return "no" if no and not yes else "yes" if yes and not no else ""


def parse_page(html, url, today):
    """(fields, [warnings]). Raises Layout when the page has no title or no status we understand."""
    root = tree(html)
    name = one_line(root.find("scholarship-content__title")) or one_line(root.find("mgpb-hero__heading"))
    if not name:
        raise Layout("no scholarship title on the page")
    word = one_line(root.find("scholarship-content__status")).lower()
    if not word:
        raise Layout("no status on the page")
    if word not in STATUS_WORDS:
        raise Layout(f"unknown status {word[:40]!r}")
    status = STATUS_WORDS[word]
    facts, warnings = _facts(root), []

    banner = root.find("mgpb-application-banner__heading")
    banner_text = one_line(banner)
    note = cut(" ".join(text_of(root.find("mgpb-application-banner__main")).split()), SHORT)
    if status == "open" and re.search(r"\bclosed\b", banner_text, re.I):
        warnings.append("status says open but the banner says closed")

    listed = [one_line(root.find("scholarship-content__deadline"), without=("deadline",)), facts.get("deadline", "")]
    after = re.split(r"\bdeadline\b", banner_text, maxsplit=1, flags=re.I)
    listed.append(after[1].strip(" -–—:") if len(after) == 2 else "")
    listed = list(dict.fromkeys(t for t in listed if t))
    dates = read_dates(listed)
    deadline = "Needs Verification"
    if status != "closed_monitor":  # a closed page's dates are last cycle's
        if len(dates) == 1:
            deadline = dates[0]  # as written, in the site's own time zone
        elif len(dates) > 1:
            warnings.append("the page shows different deadline dates")
        elif any(re.fullmatch(r"rolling", t, re.I) for t in listed):
            deadline = "rolling"

    award = cut(facts.get("award amount", ""), SHORT)
    low, high = award_range(award)
    if low and high and int(low) > int(high):
        low, high = "", ""
    low, high = (v if len(v) <= 9 else "" for v in (low, high))

    def section(cls):
        return text_of(root.find(cls), without=("scholarship-content__heading",))

    eligibility, awards = section("scholarship-content__eligibility"), section("scholarship-content__awards")
    requirements = section("scholarship-content__requirements")
    if not eligibility:
        warnings.append("no eligibility section")
    extra = [f"{label.title()}: {facts[label]}" for label in ("institutions", "state/territory") if facts.get(label)]
    recs = [line.lstrip("• ") for line in requirements.split("\n") if re.search(r"\brecommendations?\b|\bletters? of\b", line, re.I)]
    notes = [note] if note else []
    if award:
        notes.append(f"Award (as listed): {award}")
    if listed:
        notes.append("Deadline (as listed): " + " / ".join(listed))
    fields = {
        "organization": ORGANIZATION, "name": cut(name, 200), "url": url, "source_url": "",
        "award_min": low, "award_max": high, "award_type": award_type(award, name),
        "renewable": renewable(award + "\n" + awards), "need_based": need_based(eligibility + " . " + awards),
        "recommendations": cut(" ".join(recs), SHORT), "eligibility": cut("\n".join([eligibility, *extra]).strip(), LONG),
        "notes": cut("\n".join(notes), LONG), "deadline": deadline, "status": status,
        "priority": "monitor" if status == "closed_monitor" else "needs_my_check", "last_verified": today.isoformat(),
    }
    for key in ("name", "eligibility", "recommendations", "notes"):
        fields[key] = no_formula(fields[key])
    return fields, warnings

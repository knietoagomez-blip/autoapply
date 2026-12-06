"""Bring applications a person already sent, kept in their own spreadsheet, into their tracker.

Reads .csv or .xlsx (no extra packages). Columns are matched by their header names (Company / Firm,
Job title / Role / Position, Location, URL / Link, Date applied, Status / Stage, Notes), and each
different value of the status column gets an action:

    submitted     add as Submitted (applied, waiting, assessment, offer ...)
    interviewing  add as Submitted with the Interviewing flag on
    skip          leave out (rejected, denied, ghosted, withdrawn ...)

A job that is already in the tracker is updated instead of added twice: it becomes Submitted (unless it
already counts as sent), gets the flag, and keeps everything else. A skipped job that is in the tracker and
not yet sent becomes Skipped, so a run never applies to it again.

Does not import paths.py (web.py serves several people). Used by web.py and import_tracker.py.
"""
import csv
import hashlib
import io
import re
import zipfile
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import ats
import dedupe
import protect

FIELDS = ["firm", "title", "location", "url", "date", "status", "notes"]
FIELD_LABELS = {"firm": "Company", "title": "Role", "location": "Location", "url": "Link",
                "date": "Date applied", "status": "Status", "notes": "Notes"}
HEADERS = {  # (exact header, header containing) checked against the cleaned header; exact matches go first
    "firm": (r"company|firm|employer|organi[sz]ation|bank|company name|firm name", r"company|firm|employer"),
    "title": (r"job title|title|role|position|job|role title|position title|job name", r"title|role|position"),
    "location": (r"location|city|office|place|where", r"location|city"),
    "url": (r"url|link|job link|posting|job url|application link|link to job|posting link", r"url|link"),
    "date": (r"date applied|applied|applied on|date|application date|submitted on", r"applied|date"),
    "status": (r"status|stage|outcome|result|application status|response", r"status|stage|outcome"),
    "notes": (r"notes?|comments?|remarks?", r"note|comment"),
}
ACTIONS = ("submitted", "interviewing", "skip")
# Status words. Checked in this order, so "interview - rejected" is a skip.
SKIP_WORDS = r"reject|denied|deny|declin|ghost|no response|no reply|not selected|not moving|unsuccessful|" \
             r"withdr[ae]w|closed|cancel|turned down|dead|lost|\bno\b|\bx\b|👻|❌"
INTERVIEW_WORDS = r"interview|super ?day|final round|first round|second round|phone screen|screen(ing)? call|" \
                  r"\bhirevue\b|on-?site|coffee chat|recruiter call"
APPLIED_WORDS = r"appl|submit|wait|pending|review|sent|assess|\boa\b|online test|test|case|offer|accept|" \
                r"progress|in process|^$"
SENT = ("submitted", "submitted?", "check")
MAX_BYTES = 5_000_000


class ImportError_(ValueError):
    pass


# ---------- reading ----------

def read_table(filename, data):
    """(header, rows) from .csv or .xlsx bytes. Empty rows are dropped, cells are stripped strings."""
    if len(data) > MAX_BYTES:
        raise ImportError_("That file is over 5 MB. Save just the tracker sheet and try again.")
    if data[:2] == b"PK" or (filename or "").lower().endswith((".xlsx", ".xlsm")):
        table = _xlsx(data)
    else:
        table = _csv(data)
    table = [[_cell(c) for c in r] for r in table]
    table = [r for r in table if any(r)]
    if not table:
        raise ImportError_("The file is empty.")
    head, rows = table[0], table[1:]
    width = max(len(r) for r in table)
    head += [""] * (width - len(head))
    return head, [r + [""] * (width - len(r)) for r in rows]


def _cell(v):
    return re.sub(r"[ \t]+", " ", str(v if v is not None else "").replace("\r\n", "\n").replace("\r", "\n")).strip()


def _csv(data):
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("latin-1")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    try:
        return list(csv.reader(io.StringIO(text, newline=""), dialect))
    except csv.Error as e:
        raise ImportError_(f"That file can't be read as CSV ({e}).") from e


NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _xlsx(data):
    """The first sheet's values. Cells formatted as dates come back as YYYY-MM-DD."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        first = wb.find("m:sheets/m:sheet", NS)
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels if r.get("Id") == first.get(REL))
        sheet = ET.fromstring(z.read("xl/" + target.lstrip("/").removeprefix("xl/")))
        date_styles = _date_styles(z)
    except (zipfile.BadZipFile, KeyError, ET.ParseError, StopIteration, AttributeError) as e:
        raise ImportError_("That file can't be read as an Excel workbook. Save it as .xlsx or .csv.") from e
    out = []
    for row in sheet.iter(f"{{{NS['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", NS):
            col = _col(c.get("r", ""))
            kind, v = c.get("t"), c.find("m:v", NS)
            if kind == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            elif v is None:
                val = ""
            elif kind == "s":
                val = shared[int(v.text)]
            elif kind in ("str", "e", "b"):
                val = v.text or ""
            else:
                val = v.text or ""
                if int(c.get("s", "0")) in date_styles and re.fullmatch(r"\d+(\.\d+)?", val):
                    val = (datetime(1899, 12, 30) + timedelta(days=float(val))).date().isoformat()
                elif re.fullmatch(r"-?\d+\.0", val):
                    val = val[:-2]
            cells[col if col is not None else len(cells)] = val
        if cells:
            out.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return out


def _col(ref):
    m = re.match(r"([A-Z]+)", ref)
    if not m:
        return None
    n = 0
    for ch in m[1]:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _date_styles(z):
    """Indexes of cell styles that show a date."""
    if "xl/styles.xml" not in z.namelist():
        return set()
    st = ET.fromstring(z.read("xl/styles.xml"))
    custom = {int(f.get("numFmtId")): f.get("formatCode", "") for f in st.findall("m:numFmts/m:numFmt", NS)}
    builtin_dates = set(range(14, 23)) | {45, 46, 47}
    out = set()
    xfs = st.find("m:cellXfs", NS)
    for i, xf in enumerate(xfs.findall("m:xf", NS) if xfs is not None else []):
        fid = int(xf.get("numFmtId", "0"))
        code = re.sub(r'"[^"]*"|\[[^\]]*\]', "", custom.get(fid, "")).lower()
        if fid in builtin_dates or (code and re.search(r"[dy]", code)):
            out.add(i)
    return out


# ---------- columns and statuses ----------

def guess_columns(header):
    """{field: column index or None}. Each column is used once."""
    clean = [" ".join(re.sub(r"[^a-z0-9]+", " ", h.lower()).split()) for h in header]
    out, used = {}, set()
    for exact_pass in (True, False):
        for f in FIELDS:
            if out.get(f) is not None:
                continue
            exact, loose = HEADERS[f]
            hit = next((i for i, h in enumerate(clean) if h and i not in used
                        and (re.fullmatch(exact, h) if exact_pass else re.search(loose, h))), None)
            if hit is not None:
                out[f] = hit
                used.add(hit)
    return {f: out.get(f) for f in FIELDS}


def _possible_rows(probe, rows):
    """Every row dedupe.match would call a 'possible' match for this job (same employer + title, place
    compatible, not another requisition of one system)."""
    firm, title, place = dedupe.employer(probe.get("firm")), dedupe._plain(probe.get("title")), dedupe._place(probe.get("location"))
    req, out = dedupe.requisition(probe.get("url")), []
    for r in rows:
        if dedupe.employer(r.get("firm")) != firm or dedupe._plain(r.get("title")) != title:
            continue
        other_place = dedupe._place(r.get("location"))
        if place and other_place and place != other_place:
            continue
        other = dedupe.requisition(r.get("url"))
        if req and other and req[0] == other[0]:
            continue
        out.append(r)
    return out


_NEG_REJECT = protect._NEGATED_PHRASE  # one negation rule for import, review and the history gate


def status_rejected(value):
    """True when a status word says the firm said no. Negations ("not been rejected", "hasn't yet been
    rejected") and the person's own refusals ("I declined", "I turned down the offer") are no; a bare
    "Declined" (a status cell, not a sentence) stays a rejection."""
    v = protect._FIRST_PERSON.sub(" ", value or "")
    v = _NEG_REJECT.sub(" ", v)
    if protect.is_rejection(v):
        return True
    return bool(re.search(r"\bdeclin", v, re.I))


def status_action(value):
    """(action, known). Unknown words are added as Submitted but shown so a person can change it."""
    v = value.strip().lower()
    if status_rejected(v):
        return "skip", True
    v = _NEG_REJECT.sub(" ", v).strip()  # "not rejected" says nothing bad: judged by its other words
    if re.search(SKIP_WORDS, v):
        return "skip", True
    if re.search(INTERVIEW_WORDS, v):
        return "interviewing", True
    if re.search(APPLIED_WORDS, v):
        return "submitted", True
    return "submitted", False


# ---------- turning rows into tracker changes ----------

def parse_date(text, today):
    t = text.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y",
                "%b %d, %Y", "%B %d, %Y", "%Y/%m/%d"):
        try:
            d = datetime.strptime(t, fmt).date()
            return d.isoformat() if 2000 < d.year and d <= today else ""  # a typo'd year stays in the notes only
        except ValueError:
            pass
    for fmt in ("%m/%d", "%d %b", "%d %B", "%b %d", "%B %d"):  # no year: the last time that date came round
        try:
            d = datetime.strptime(f"{t} {today.year}", fmt + " %Y").date()
        except ValueError:
            continue
        return (d if d <= today else d.replace(year=today.year - 1)).isoformat()
    return ""


def is_link(text):
    return bool(re.fullmatch(r"https?://\S+", text.strip()))


def _key(*parts):
    return hashlib.sha1("|".join(dedupe._plain(p) for p in parts).encode()).hexdigest()[:10]


def _same_line(a, b, key_a, key_b):
    """Two lines of one file name the same job: same link or requisition; with no link on either, same key."""
    if a["url"] and b["url"]:
        return (dedupe.canonical_url(a["url"]) == dedupe.canonical_url(b["url"])
                or bool(dedupe.requisition(a["url"]) and dedupe.requisition(a["url"]) == dedupe.requisition(b["url"])))
    return not a["url"] and not b["url"] and key_a == key_b


def _linkedin_host(url):
    host = (urlsplit(url).hostname or "").lower()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def _two_postings(probe, row):
    """Both sides have a real, different, non-LinkedIn link: two postings, not one."""
    a, b = (probe.get("url") or "").strip(), (row.get("url") or "").strip()
    if not is_link(a) or not is_link(b):
        return False
    if any(_linkedin_host(u) for u in (a, b)):  # the host, not a utm_source=linkedin.com query
        return False
    return dedupe.canonical_url(a) != dedupe.canonical_url(b)


def _update_row(hit, action, rejected, run_note, my_notes):
    """Apply one imported line to one existing row. Returns ("update" | "unchanged" | "skip", why)."""
    if action == "skip":
        if hit.get("status") not in SENT and hit.get("status") != "skipped":
            why = f"in the tracker as {hit.get('status')}: becomes skipped"
            hit["status"] = "skipped"
            hit["notes"] = _join(hit.get("notes"), run_note)
            if rejected:
                hit["outcome"] = "rejected"
                why += ", outcome rejected"
            return "update", why
        if rejected and (hit.get("outcome") or "") != "rejected":
            hit["outcome"] = "rejected"  # person-owned column, set even when the row is sent
            hit["notes"] = _join(hit.get("notes"), run_note)
            return "update", f"in the tracker as {hit.get('status')}: outcome rejected"
        return "skip", ""
    changed = []
    if rejected and (hit.get("outcome") or "") != "rejected":
        hit["outcome"] = "rejected"  # a "no" from the firm is recorded whatever action was picked
        changed.append("outcome rejected")
    if hit.get("status") not in SENT:
        changed.append(f"{hit.get('status') or 'no status'} becomes submitted")
        hit["status"] = "submitted"
    if action == "interviewing" and hit.get("interviewing") != "yes":
        changed.append("interviewing")
        hit["interviewing"] = "yes"
    if my_notes and my_notes not in (hit.get("my_notes") or ""):
        changed.append("note added")
        hit["my_notes"] = _join(hit.get("my_notes"), my_notes, "\n")
    if changed:
        hit["notes"] = _join(hit.get("notes"), run_note)
    return ("update" if changed else "unchanged"), "already in the tracker" + (": " + ", ".join(changed) if changed else "")


def plan(header, table, columns=None, actions=None, existing=(), source="", today=None):
    """What an import would do. Nothing is changed. columns: {field: index or None}, actions: {status: action}."""
    today = today or date.today()
    columns = {**guess_columns(header), **(columns or {})}
    if columns.get("firm") is None or columns.get("title") is None:
        raise ImportError_("Pick which columns hold the company and the role.")
    for f, i in columns.items():
        if f not in FIELDS or (i is not None and not (isinstance(i, int) and 0 <= i < len(header))):
            raise ImportError_(f"Unknown column for {f}.")

    def get(r, f):
        i = columns.get(f)
        return r[i] if i is not None else ""

    # status values, with the default (or chosen) action for each
    values = {}
    for r in table:
        v = get(r, "status")
        values.setdefault(v, [0, *status_action(v)])[0] += 1
    actions = dict(actions or {})
    for v, a in actions.items():
        if a not in ACTIONS:
            raise ImportError_(f"Unknown action {a!r}.")
    statuses = [{"value": v, "count": n, "action": actions.get(v, a), "known": k or v in actions}
                for v, (n, a, k) in sorted(values.items(), key=lambda x: -x[1][0])]
    act = {s["value"]: s["action"] for s in statuses}

    # one link pasted on several different jobs (a careers home page) doesn't say which job it is
    titles_by_link = {}
    for r in table:
        if is_link(get(r, "url")):
            titles_by_link.setdefault(dedupe.canonical_url(get(r, "url")), set()).add(
                (dedupe.employer(get(r, "firm")), dedupe._plain(get(r, "title"))))
    shared = {u for u, t in titles_by_link.items() if len(t) > 1}

    rows = [dict(r) for r in existing]
    items, earlier, added = [], [], []
    # first pass: every row that ANY line matches as the same job (link / requisition), so a possible
    # (employer + title) match never attaches to such a row, whichever line comes first
    same_hit = []
    known0 = [x for x in rows if (x.get("url") or "").strip()]
    for r in table:
        f0, t0 = " ".join(get(r, "firm").split()), " ".join(get(r, "title").split())
        l0 = get(r, "url").strip()
        if not f0 or not t0 or not is_link(l0) or dedupe.canonical_url(l0) in shared:
            continue
        k0, h0 = dedupe.match({"firm": f0, "title": t0, "location": " ".join(get(r, "location").split()),
                               "url": l0}, known0)
        if k0 == "same" and h0 is not None:
            same_hit.extend(dedupe.same_job_rows(rows, h0.get("url")) + [h0])
    for n, r in enumerate(table, start=2):
        firm, title = " ".join(get(r, "firm").split()), " ".join(get(r, "title").split())
        loc, link = " ".join(get(r, "location").split()), get(r, "url").strip()
        raw_status, raw_date, notes = get(r, "status"), get(r, "date"), get(r, "notes")
        item = {"line": n, "firm": firm, "title": title, "location": loc, "status": raw_status,
                "action": act[raw_status], "result": "", "why": "", "url": ""}
        items.append(item)
        if not firm or not title:
            item.update(result="ignored", why="no company or role")
            continue
        extra = []
        if link and not is_link(link):
            if len(link) <= 200:
                extra.append(f"Link column said: {link}")
            link = ""
        url = link
        if link and dedupe.canonical_url(link) in shared:
            url = f"{link.split('#')[0]}#import-{_key(firm, title, loc)}"  # still opens the page, one key per job
        elif not link:
            url = f"import:{_key(firm, title, loc)}"
        item["url"] = url
        # same link or requisition, else same employer + same title (+ same place when both say one)
        probe = {"firm": firm, "title": title, "location": loc,
                 "url": link if link and dedupe.canonical_url(link) not in shared else ""}
        rejected = status_rejected(raw_status)
        stamp = "; ".join(x for x in (raw_status and f"status: {raw_status}",
                                      raw_date and f"applied {raw_date}") if x)
        run_note = f"imported from {source}" + (f" ({stamp})" if stamp else "") if source else stamp
        my_notes = "\n".join(x for x in [notes, *extra] if x)
        # a repeat inside the file: judged like tracker matching (link / requisition first; employer + title +
        # place only when neither line has a link), so two requisitions at one firm are two jobs
        twin = next((e for e in earlier if _same_line(probe, e["probe"], _key(firm, title, loc), e["key"])), None)
        if twin is not None:
            item.update(result="duplicate", why=f"same job as line {twin['line']}")
            if rejected and twin["rows"]:  # the rejection still reaches that line's row(s), existing or added
                results = [_update_row(t, item["action"], True, run_note, "") for t in twin["rows"]]
                changed = [x for x in results if x[0] == "update"]
                if changed:
                    item.update(result="update", url=twin["rows"][0].get("url", ""),
                                why=f"same job as line {twin['line']}: " + "; ".join(x[1] for x in changed))
            continue
        entry = {"line": n, "probe": probe, "key": _key(firm, title, loc), "rows": []}
        earlier.append(entry)
        known = [x for x in rows if (x.get("url") or "").strip()]
        kind, hit = dedupe.match(probe, known)
        if kind == "possible" and any(hit is x for x in added) and probe["url"]:
            # employer + title only, and the other row came from this file with a link of its own:
            # two links are two postings, so look at the tracker's own rows only
            known = [x for x in known if not any(x is y for y in added)]
            kind, hit = dedupe.match(probe, known)
        if kind == "possible":  # employer + title only: update it only when no other row could be the one
            if len(_possible_rows(probe, known)) > 1:
                item.update(result="ambiguous", why="several rows match: pick by hand")
                continue
            if hit is not None and (any(hit is x for x in same_hit) or _two_postings(probe, hit)):
                item.update(result="ambiguous", why="different link or already matched by another line: pick by hand")
                continue
        applied = parse_date(raw_date, today)
        if hit is not None:
            # a certain match (same link or requisition): every row for that job gets the same update
            targets = dedupe.same_job_rows(rows, hit.get("url")) if kind == "same" else [hit]
            if hit not in targets:
                targets.insert(0, hit)
            entry["rows"] = targets
            if kind == "same":
                same_hit.extend(targets)
            results = [_update_row(t, item["action"], rejected, run_note, my_notes) for t in targets]
            changed = [r for r in results if r[0] == "update"]
            if item["action"] == "skip" and not changed:
                item.update(result="skip", why=raw_status or "left out")
            elif changed:
                item.update(result="update", url=hit["url"], why="; ".join(r[1] for r in changed))
            else:
                item.update(result="unchanged", url=hit["url"], why=results[0][1])
            continue
        if item["action"] == "skip":
            item.update(result="skip", why=raw_status or "left out")
            continue
        item["result"] = "add"
        has_ats = ats.tracked(rows)
        rows.append({"firm": firm, "desk": "", "title": title, "location": loc, "posted": "", "url": url,
                     "status": "submitted", "notes": run_note, "found": applied or today.isoformat(),
                     "interviewing": "yes" if item["action"] == "interviewing" else "", "my_notes": my_notes})
        if rejected:  # a "no" from the firm is recorded on a new row too, whatever action was picked
            rows[-1]["outcome"] = "rejected"
        if has_ats:  # T50
            rows[-1]["ats"] = ats.for_row(rows[-1])
        added.append(rows[-1])
        entry["rows"] = [rows[-1]]
    count = {k: sum(1 for i in items if i["result"] == k) for k in ("add", "update", "unchanged", "skip", "duplicate", "ignored", "ambiguous")}
    return {"columns": columns, "header": header, "statuses": statuses, "items": items, "counts": count,
            "interviewing": sum(1 for i in items if i["result"] in ("add", "update") and i["action"] == "interviewing"),
            "rows": rows}


def _join(a, b, sep=" | "):
    a, b = (a or "").strip(), (b or "").strip()
    return f"{a}{sep}{b}" if a and b else a or b

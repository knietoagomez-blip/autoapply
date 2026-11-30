"""Finding scholarships on scholarshipamerica.org (Phase 2). Tracking only: apply.py, find_jobs.py and the
form fillers never import this module.

crawl() reads the two scholarship sitemaps, then fetches only the pages that are due: new, changed (the
sitemap's lastmod moved), or not read for 7 days. Plain HTTPS GET through verify_programs.Fetcher (robots.txt,
checked public address, 3 s per host, 2 MB), that host only, with a daily request cap. Each page is saved on its
own, so a stopped run carries on where it was. Every failure is logged.

Finds never go into the tracker or into the person's scholarships. They go into scholarship_queue, and only
accept() writes a scholarship. What the site says is shared (discovery_pages); the queue is per person.
All tables are in data/programs.db, made with CREATE TABLE IF NOT EXISTS.
"""
import hashlib
import json
import os
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

import program_guard
import scholarship_america as sa
import scholarships
import verify_programs as vp

SOURCE = "scholarshipamerica"
MARK = "discovery: scholarshipamerica.org"  # scholarships.source_file for an accepted find
AGENT = "HandsOffScholarshipDiscovery/1.0"
DAILY_CAP, MAX_CAP = 200, 500
RECHECK_DAYS = 7
BACKOFF = (1, 2, 4, 7)  # days before a failed page is tried again
KEEP_FAILURES_DAYS = 90
DEFAULT_YEAR = 2027
WANTED = ("open", "opening_soon")
GONE = "no longer on the site"
# What counts as a change to a page. last_verified moves on every visit and priority is the person's.
HASHED = [c for c in scholarships.OPPORTUNITY if c not in ("url", "source_url")] + ["deadline", "status"]
NEW_CYCLE_DAYS = 180

SCHEMA = ["""
CREATE TABLE IF NOT EXISTS discovery_pages (
  source TEXT NOT NULL, url TEXT NOT NULL,
  lastmod TEXT NOT NULL DEFAULT '', fetched_lastmod TEXT NOT NULL DEFAULT '',
  first_seen TEXT NOT NULL DEFAULT '', listed INTEGER NOT NULL DEFAULT 1,
  fetched_at TEXT NOT NULL DEFAULT '', fails INTEGER NOT NULL DEFAULT 0, retry_after TEXT NOT NULL DEFAULT '',
  last_result TEXT NOT NULL DEFAULT '', parsed TEXT NOT NULL DEFAULT '', parsed_hash TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (source, url))
""", """
CREATE TABLE IF NOT EXISTS discovery_requests (day TEXT PRIMARY KEY, n INTEGER NOT NULL)
""", """
CREATE TABLE IF NOT EXISTS discovery_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, finished_at TEXT NOT NULL DEFAULT '',
  dry_run INTEGER NOT NULL DEFAULT 0, stopped TEXT NOT NULL DEFAULT '')
""", """
CREATE TABLE IF NOT EXISTS discovery_failures (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL, at TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL, result TEXT NOT NULL)
""", """
CREATE TABLE IF NOT EXISTS scholarship_queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, url TEXT NOT NULL, source_url TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'new', state TEXT NOT NULL DEFAULT 'pending',
  proposal TEXT NOT NULL, proposal_hash TEXT NOT NULL,
  decided TEXT NOT NULL DEFAULT '', changed TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
  scholarship_id INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT '',
  UNIQUE (profile, url))
"""]


class CapReached(Exception):
    """Today's requests are used up. Not a Stop, so the fetcher can't mistake it for a broken page."""


class Halt(Exception):
    """The whole run must stop. The message says why."""


def connect(db):
    con = scholarships.connect(db)
    con.isolation_level = None  # every statement is saved at once unless inside _transaction
    for table in SCHEMA:
        con.execute(table)
    return con


@contextmanager
def _transaction(con):
    con.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def digest(fields):
    return hashlib.sha256(json.dumps([fields.get(c, "") for c in HASHED]).encode()).hexdigest()


def differences(old, new):
    return [c for c in HASHED if old.get(c, "") != new.get(c, "")]


# ---------- one run at a time ----------

def _alive(pid):
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


@contextmanager
def run_lock(db):
    path = db.parent / "discovery.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            try:
                pid = int(path.read_text() or 0)
            except (OSError, ValueError):
                pid = 0
            if pid > 0 and _alive(pid):
                raise Halt("another discovery run is going")
            path.unlink(missing_ok=True)  # left behind by a run that died
    else:
        raise Halt("another discovery run is going")
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


# ---------- fetching ----------

def network_send(host, target, ip):
    return vp.send(host, target, ip, agent=AGENT, accept="text/html,text/plain,application/xml,text/xml")


def used_today(con, day):
    row = con.execute("SELECT n FROM discovery_requests WHERE day=?", (day,)).fetchone()
    return row["n"] if row else 0


def _counted(con, send, cap, today, tally):
    """Every request, robots.txt and redirect hops too: this host only, counted before it is sent."""
    def wrapped(host, target, ip):
        if host != sa.HOST:
            raise vp.Stop(f"refused: redirect to another site ({host[:80]})")
        day = today().isoformat()
        if used_today(con, day) >= cap:
            raise CapReached()
        con.execute("INSERT INTO discovery_requests (day, n) VALUES (?, 1) "
                    "ON CONFLICT (day) DO UPDATE SET n = n + 1", (day,))
        tally["requests"] += 1
        return send(host, target, ip)
    return wrapped


def due_pages(con, today):
    """[(reason, row)] in the order they get fetched: new, changed, weekly (open ones first), failed earlier."""
    week_ago = (today - timedelta(days=RECHECK_DAYS)).isoformat()
    out = []
    for r in con.execute("SELECT * FROM discovery_pages WHERE source=? AND listed=1 ORDER BY url", (SOURCE,)).fetchall():
        if r["fails"]:
            if r["retry_after"] <= today.isoformat():
                out.append(((3, 0, r["retry_after"]), "retry", r))
        elif not r["fetched_at"]:
            out.append(((0, 0, ""), "new", r))
        elif r["lastmod"] != r["fetched_lastmod"]:
            out.append(((1, 0, ""), "changed", r))
        elif r["fetched_at"][:10] <= week_ago:
            is_open = json.loads(r["parsed"] or "{}").get("status") in WANTED
            out.append(((2, 0 if is_open else 1, r["fetched_at"]), "weekly", r))
    return [(reason, r) for _, reason, r in sorted(out, key=lambda x: (x[0], x[2]["url"]))]


def crawl(db, fetcher=None, cap=DAILY_CAP, dry_run=False, only=None, now=datetime.now, say=print):
    """Read the sitemaps and the pages that are due. Returns a summary dict.

    dry_run: reads robots.txt and the sitemaps (counted against the cap), says what a run would fetch,
    fetches no scholarship page and saves nothing about pages."""
    if not 1 <= cap <= MAX_CAP:
        raise ValueError(f"--cap must be 1 to {MAX_CAP}")
    fetcher = fetcher or vp.Fetcher(send=network_send)
    fetcher.agent = AGENT
    out = {"requests": 0, "fetched": 0, "new": 0, "changed": 0, "failures": 0, "due": {}, "stopped": ""}
    today = lambda: now().date()
    with run_lock(db):
        con = connect(db)
        try:
            run_id = con.execute("INSERT INTO discovery_runs (started_at, dry_run) VALUES (?, ?)",
                                 (now().isoformat(timespec="seconds"), int(dry_run))).lastrowid
            con.execute("DELETE FROM discovery_failures WHERE at < ?",
                        ((today() - timedelta(days=KEEP_FAILURES_DAYS)).isoformat(),))
            real_send = fetcher.send
            fetcher.send = _counted(con, real_send, cap, today, out)

            def fail(url, stage, result):
                out["failures"] += 1
                con.execute("INSERT INTO discovery_failures (run_id, at, url, stage, result) VALUES (?,?,?,?,?)",
                            (run_id, now().isoformat(timespec="seconds"), url, stage, result[:300]))
                say(f"FAILED ({stage}) {url}: {result}")

            try:
                _cool_down(con, now())
                _run(con, fetcher, out, fail, dry_run, only, now, say)
            except CapReached:
                out["stopped"] = "daily cap reached, the rest is kept for later"
                fail("", "cap", out["stopped"])
            except Halt as e:
                out["stopped"] = str(e)
                fail("", "run", out["stopped"])
            finally:
                fetcher.send = real_send
                con.execute("UPDATE discovery_runs SET finished_at=?, stopped=? WHERE id=?",
                            (now().isoformat(timespec="seconds"), out["stopped"], run_id))
        finally:
            con.close()
    return out


def _cool_down(con, now):
    since = (now - timedelta(hours=24)).isoformat(timespec="seconds")
    if con.execute("SELECT 1 FROM discovery_runs WHERE finished_at > ? AND stopped LIKE '%HTTP 429%'", (since,)).fetchone():
        raise Halt("the site asked us to slow down in the last 24 hours, not asking again yet")


def _blocks_run(message):
    if "redirect to another site" in message:  # that one page is odd; nothing was sent to the other site
        return False
    return "robots.txt" in message or re.search(r"HTTP (401|403|429)\b", message) or "CAPTCHA" in message \
        or "login wall" in message


def _read_sitemaps(fetcher, fail, say):
    listed, complete = {}, True
    for address in sa.SITEMAPS:
        try:
            _, xml = fetcher.page(address, kinds=("xml",))
            pages, ignored = sa.parse_sitemap(xml)
        except (vp.Stop, sa.Layout) as e:
            fail(address, "sitemap", str(e))
            if _blocks_run(str(e)):
                raise Halt(str(e))
            complete = False
            continue
        if ignored:
            say(f"{len(ignored)} addresses in {address} aren't scholarship pages, ignored")
        listed.update(pages)
    if not listed:
        raise Halt("neither sitemap could be read")
    return listed, complete


def _run(con, fetcher, out, fail, dry_run, only, now, say):
    listed, complete = _read_sitemaps(fetcher, fail, say)
    today = now().date()
    # A dry run does the same bookkeeping and then takes it back.
    con.execute("SAVEPOINT listing")
    for url, lastmod in listed.items():
        con.execute("INSERT INTO discovery_pages (source, url, lastmod, first_seen) VALUES (?,?,?,?) "
                    "ON CONFLICT (source, url) DO UPDATE SET lastmod=excluded.lastmod, listed=1",
                    (SOURCE, url, lastmod, today.isoformat()))
    if complete:  # a page is only "gone" when both sitemaps were read
        for r in con.execute("SELECT url FROM discovery_pages WHERE source=? AND listed=1", (SOURCE,)).fetchall():
            if r["url"] not in listed:
                con.execute("UPDATE discovery_pages SET listed=0 WHERE source=? AND url=?", (SOURCE, r["url"]))
    due = due_pages(con, today)
    for reason, _ in due:
        out["due"][reason] = out["due"].get(reason, 0) + 1
    if dry_run:
        con.execute("ROLLBACK TO listing")
    con.execute("RELEASE listing")
    say(f"{len(listed)} pages listed. Due: " + (", ".join(f"{n} {k}" for k, n in out["due"].items()) or "none"))
    if dry_run:
        for reason, r in due[:10]:
            say(f"  would fetch ({reason}) {r['url']}")
        return
    broken_in_a_row = server_errors = 0
    for reason, r in due[:only]:
        url = r["url"]
        try:
            final, html = fetcher.page(url)
            if not sa.page_url_ok(final):
                raise vp.Stop("redirected away from the scholarship pages")
            vp.check_wall(*vp.page_text(html))
            fields, warnings = sa.parse_page(html, url, now().date())
        except (vp.Stop, sa.Layout) as e:
            message = str(e)
            fails = r["fails"] + 1
            wait = RECHECK_DAYS if re.search(r"HTTP (404|410)\b", message) else BACKOFF[min(fails, len(BACKOFF)) - 1]
            con.execute("UPDATE discovery_pages SET fails=?, retry_after=?, last_result=? WHERE source=? AND url=?",
                        (fails, (now().date() + timedelta(days=wait)).isoformat(), message[:300], SOURCE, url))
            fail(url, "parse" if isinstance(e, sa.Layout) else "page", message)
            if _blocks_run(message):
                raise Halt(message)
            server_errors = server_errors + 1 if re.search(r"HTTP 5\d\d\b", message) else 0
            broken_in_a_row = broken_in_a_row + 1 if isinstance(e, sa.Layout) else 0
            if server_errors >= 2:
                raise Halt("the site is returning server errors")
            if broken_in_a_row >= 5:
                raise Halt("5 pages in a row don't look as expected, the reader needs an update")
            continue
        broken_in_a_row = server_errors = 0
        for w in warnings:
            fail(url, "warning", w)
        new_hash = digest(fields)
        if not r["parsed_hash"]:
            out["new"] += 1
        elif r["parsed_hash"] != new_hash:
            out["changed"] += 1
        con.execute("UPDATE discovery_pages SET fetched_at=?, fetched_lastmod=lastmod, fails=0, retry_after='', "
                    "last_result='ok', parsed=?, parsed_hash=? WHERE source=? AND url=?",
                    (now().isoformat(timespec="seconds"), json.dumps(fields), new_hash, SOURCE, url))
        out["fetched"] += 1


# ---------- the review queue ----------

def _mine(con, profile):
    """({cleaned link: scholarship id}, {lower-case name: "organization / name"}) of the person's own list."""
    links, names = {}, {}
    for r in con.execute("SELECT id, organization, name, url, source_url FROM scholarships WHERE profile=?", (profile,)):
        for u in (r["url"], r["source_url"]):
            if u:
                links[program_guard.clean(u)] = r["id"]
        names[r["name"].strip().casefold()] = f"{r['organization']} / {r['name']}"
    return links, names


def sync_queue(db, profile, include_closed=False, now=datetime.now):
    """Bring the person's queue up to date with what has been read. No network. Returns how many now wait."""
    con = connect(db)
    stamp = now().isoformat(timespec="seconds")
    try:
        with scholarships.LOCK, _transaction(con):
            links, names = _mine(con, profile)
            have = {r["url"]: r for r in con.execute("SELECT * FROM scholarship_queue WHERE profile=?", (profile,))}
            for page in con.execute("SELECT * FROM discovery_pages WHERE source=? AND parsed!='' ORDER BY url", (SOURCE,)).fetchall():
                url, fields, h = page["url"], json.loads(page["parsed"]), page["parsed_hash"]
                sid = links.get(program_guard.clean(url))
                gone = "" if page["listed"] else GONE
                q = have.get(url)
                if q is None:
                    if sid:  # already on their list: remember the page as it is, so only later changes show
                        state, decided = "in_list", page["parsed"]
                    elif fields["status"] in WANTED or include_closed:
                        state, decided = "pending", ""
                    else:
                        continue
                    same = names.get(fields["name"].strip().casefold())
                    note = gone or (f"maybe already in your list: {same}" if same and not sid else "")
                    con.execute("INSERT INTO scholarship_queue (profile, url, state, proposal, proposal_hash, decided, note, "
                                "scholarship_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (profile, url, state, page["parsed"], h, decided, note, sid, stamp, stamp))
                    continue
                update = {}
                if q["state"] == "pending" and q["kind"] == "new" and sid:  # they added it themselves meanwhile
                    update.update(state="in_list", scholarship_id=sid, decided=page["parsed"])
                if q["proposal_hash"] != h:
                    update.update(proposal=page["parsed"], proposal_hash=h, updated_at=stamp)
                    old = json.loads(q["decided"] or "{}")
                    changed = differences(old, fields) if old else []
                    on_list = q["scholarship_id"] is not None
                    if q["state"] in ("accepted", "in_list") and changed:
                        update.update(state="pending", kind="update", changed=",".join(changed))
                    elif q["state"] == "pending" and q["kind"] == "update":
                        update.update(changed=",".join(changed))
                        if not changed:  # changed back before it was looked at
                            update.update(state="accepted", kind="new")
                    elif q["state"] == "rejected" and not on_list and _worth_asking_again(old, json.loads(q["proposal"]), fields):
                        update.update(state="pending", changed=",".join(changed))
                if gone and update.get("state", q["state"]) == "pending" and q["note"] != gone:
                    update["note"] = gone
                elif not gone and q["note"] == GONE:
                    update["note"] = ""
                if update:
                    con.execute(f"UPDATE scholarship_queue SET {', '.join(k + '=?' for k in update)} WHERE id=?",
                                [*update.values(), q["id"]])
            return con.execute("SELECT COUNT(*) FROM scholarship_queue WHERE profile=? AND state='pending'", (profile,)).fetchone()[0]
    finally:
        con.close()


def _worth_asking_again(decided, before, new):
    """After "no": only when it opens again, or shows a different deadline date than the one turned down."""
    reopened = before["status"] not in WANTED and new["status"] in WANTED
    dates = (decided.get("deadline", ""), new["deadline"])
    return reopened or (all(scholarships.date_ok(d) for d in dates) and dates[0] != dates[1])


def _item(r):
    out = {k: r[k] for k in ("id", "url", "kind", "state", "note", "scholarship_id", "created_at", "updated_at")}
    out["proposal"] = json.loads(r["proposal"])
    out["changed"] = [c for c in r["changed"].split(",") if c]
    return out


def queue_items(db, profile, state="pending"):
    if not db.exists():
        return []
    con = connect(db)
    try:
        return [_item(r) for r in con.execute(
            "SELECT * FROM scholarship_queue WHERE profile=? AND state=? ORDER BY id", (profile, state))]
    finally:
        con.close()


def get_item(db, profile, item_id):
    if db.exists():
        con = connect(db)
        try:
            r = con.execute("SELECT * FROM scholarship_queue WHERE id=? AND profile=?", (int(item_id), profile)).fetchone()
            if r:
                return _item(r)
        finally:
            con.close()
    raise KeyError("No such item in your review queue")


def _waiting(con, profile, item_id):
    q = con.execute("SELECT * FROM scholarship_queue WHERE id=? AND profile=?", (int(item_id), profile)).fetchone()
    if q is None:
        raise KeyError("No such item in your review queue")
    if q["state"] != "pending":
        raise ValueError(f"Item {item_id} isn't waiting for review (it is {q['state']})")
    return q


def decide(db, profile, item_id, action, now=datetime.now):
    """"reject" or "ignore". Rejecting an update keeps your list as it is and asks again only if the page
    changes again. "ignore" never comes back."""
    if action not in ("reject", "ignore"):
        raise ValueError("action must be reject or ignore")
    get_item(db, profile, item_id)
    con = connect(db)
    try:
        with scholarships.LOCK, _transaction(con):
            q = _waiting(con, profile, item_id)
            state = "ignored" if action == "ignore" else "accepted" if q["kind"] == "update" else "rejected"
            stamp = now().isoformat(timespec="seconds")
            con.execute("UPDATE scholarship_queue SET state=?, decided=proposal, changed='', decided_at=?, updated_at=? "
                        "WHERE id=?", (state, stamp, stamp, q["id"]))
            return state
    finally:
        con.close()


def accept(db, profile, item_id, year=None, organization=None, now=datetime.now):
    """Put a waiting item on the person's scholarship list (or apply a page change to it).
    my_status, my_notes, submitted_at and priority are never changed on an existing year."""
    get_item(db, profile, item_id)
    if year is not None and not re.fullmatch(r"20\d\d", str(year)):
        raise ValueError("Year must be like 2027")
    con = connect(db)
    try:
        with scholarships.LOCK, _transaction(con):
            q = _waiting(con, profile, item_id)
            fields = json.loads(q["proposal"])
            stamp = now().isoformat(timespec="seconds")
            if q["kind"] == "update":
                sid, year = q["scholarship_id"], _apply_update(con, q, fields, year, organization)
            else:
                sid, year = _add(con, profile, fields, int(year or DEFAULT_YEAR), organization, stamp)
            con.execute("UPDATE scholarship_queue SET state='accepted', kind='new', decided=proposal, changed='', "
                        "scholarship_id=?, decided_at=?, updated_at=? WHERE id=?", (sid, stamp, stamp, q["id"]))
            return {"scholarship_id": sid, "year": year}
    finally:
        con.close()


def _add(con, profile, fields, year, organization, stamp):
    rec = {**fields, "cycle_year": str(year)}
    if organization:
        rec["organization"] = organization.strip()
    bad = scholarships.check_row(rec)
    if bad:
        raise ValueError("Can't accept: " + "; ".join(f"{f}: {why}" for f, _, why in bad))
    key = scholarships.key_of(rec["organization"], rec["name"])
    if con.execute("SELECT 1 FROM scholarships WHERE profile=? AND key_org=? AND key_name=?", (profile, *key)).fetchone():
        raise ValueError(f"Your list already has {rec['organization']} / {rec['name']}. Reject or ignore this item.")
    order = con.execute("SELECT COALESCE(MAX(file_order), -1) + 1 FROM scholarships WHERE profile=?", (profile,)).fetchone()[0]
    columns = scholarships.OPPORTUNITY
    sid = con.execute(f"INSERT INTO scholarships (profile, key_org, key_name, {', '.join(columns)}, file_order, imported_at, "
                      f"source_file) VALUES ({', '.join('?' * (len(columns) + 6))})",
                      [profile, *key, *[rec[c] for c in columns], order, stamp, MARK]).lastrowid
    _add_year(con, sid, year, rec)
    return sid, year


def _add_year(con, sid, year, values):
    columns = scholarships.CYCLE
    con.execute(f"INSERT INTO scholarship_cycles (scholarship_id, year, {', '.join(columns)}) "
                f"VALUES ({', '.join('?' * (len(columns) + 2))})", [sid, year, *[values[c] for c in columns]])


def _apply_update(con, q, fields, year, organization):
    if organization:
        raise ValueError("--org is only for a new find")
    sid, changed = q["scholarship_id"], q["changed"].split(",")
    latest = con.execute("SELECT * FROM scholarship_cycles WHERE scholarship_id=? ORDER BY year DESC LIMIT 1", (sid,)).fetchone()
    if year is None:
        if latest is None or _looks_like_new_cycle(latest, fields):
            raise ValueError("This looks like a new year's cycle. Say which with --year, so last cycle's record is kept.")
        year = latest["year"]
    year = int(year)
    # Only what the page changed, and only values it states. The name and organization are how the row is
    # found again, so they stay as they are.
    own = [c for c in changed if c in scholarships.OPPORTUNITY and c not in ("name", "organization") and fields.get(c)]
    if own:
        con.execute(f"UPDATE scholarships SET {', '.join(c + '=?' for c in own)} WHERE id=?", [fields[c] for c in own] + [sid])
    cycle = con.execute("SELECT * FROM scholarship_cycles WHERE scholarship_id=? AND year=?", (sid, year)).fetchone()
    if cycle is None:
        _add_year(con, sid, year, {**fields, "priority": latest["priority"] if latest else fields["priority"]})
        return year
    values = {"last_verified": fields["last_verified"]}
    if "status" in changed:
        values["status"] = fields["status"]
    if "deadline" in changed and fields["deadline"] != "Needs Verification":  # never trade a date for "don't know"
        values["deadline"] = fields["deadline"]
    con.execute(f"UPDATE scholarship_cycles SET {', '.join(k + '=?' for k in values)} WHERE id=?",
                [*values.values(), cycle["id"]])
    return year


def _looks_like_new_cycle(cycle, fields):
    old, new = cycle["deadline"], fields["deadline"]
    if scholarships.date_ok(old) and scholarships.date_ok(new):
        if (date.fromisoformat(new) - date.fromisoformat(old)).days >= NEW_CYCLE_DAYS:
            return True
    return cycle["my_status"] == "submitted" and cycle["status"] == "closed_monitor" and fields["status"] in WANTED


def failures(db, days=7, today=None):
    if not db.exists():
        return []
    since = ((today or date.today()) - timedelta(days=days)).isoformat()
    con = connect(db)
    try:
        return [dict(r) for r in con.execute(
            "SELECT at, stage, url, result FROM discovery_failures WHERE at >= ? ORDER BY id", (since,))]
    finally:
        con.close()

"""Pull Summer 2027 postings from each firm's career site into tracker.csv.

Run daily:  python find_jobs.py                  # the one profile (or --profile NAME)
            python find_jobs.py --profile all    # search once, add new rows to everyone's tracker
"""
import hashlib
import html
import json
import sys
import re
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
import os

import paths
paths.require_profiles()

import requests
import yaml

if paths.ACTIVE:
    paths.ACTIVE.load_secrets()
else:  # --profile all: only the shared keys (Apify, Firecrawl) are needed
    from envfile import load_secrets
    load_secrets(paths.DATA_ROOT / "secrets.env", skip=paths.PERSONAL_KEYS)

import approval
import ats
import removed
import dedupe
import deadlines
import job_tags
import eligibility
from classify import categorize, profile_settings, tier
from tracker import load_rows, save_rows

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}


def plain_text(html_text):
    """Job description HTML -> plain text (for eligibility checks)."""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html_text or "")
    t = re.sub(r"(?i)<br\s*/?>|</(p|li|div|h\d)>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return "\n".join(" ".join(line.split()) for line in t.splitlines() if line.strip())


def workday_jobs(url, query, cap=200):
    """Uses the public JSON search behind any *.myworkdayjobs.com career site.
    Each job carries "_detail": the JSON address of its full posting, fetched later only when needed."""
    u = urlparse(url)
    host = u.netloc
    tenant = host.split(".")[0]
    parts = [p for p in u.path.split("/") if p and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)]
    site = parts[0]
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    out, offset, total = [], 0, None
    while True:
        r = requests.post(api, headers=UA, timeout=30,
                          json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": query})
        r.raise_for_status()
        data = r.json()
        if total is None:
            total = data.get("total", 0)
        posts = data.get("jobPostings", [])
        for p in posts:
            if "externalPath" not in p:
                continue
            out.append({
                "title": p.get("title", ""),
                "location": p.get("locationsText", ""),
                "posted": p.get("postedOn", ""),
                "url": f"https://{host}/en-US/{site}{p['externalPath']}",
                "_detail": f"https://{host}/wday/cxs/{tenant}/{site}{p['externalPath']}",
            })
        offset += 20
        if not posts or offset >= total or offset >= cap:
            if total > cap:
                print(f"  NOTE: {host} '{query}' has {total} results; only the first {cap} were read "
                      f"(raise search: workday_max_results, or use a narrower query)")
            return out


def workday_detail(api):
    """Full description of one Workday posting (public JSON, no login)."""
    r = requests.get(api, headers=UA, timeout=30)
    r.raise_for_status()
    info = r.json().get("jobPostingInfo") or {}
    return plain_text(info.get("jobDescription", ""))


def greenhouse_jobs(token):
    # content=true puts each description in the same response: no extra request per job
    r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true", headers=UA, timeout=30)
    r.raise_for_status()
    return [{"title": j["title"], "location": (j.get("location") or {}).get("name", ""),
             "posted": j.get("updated_at", "")[:10], "url": j["absolute_url"],
             "desc": plain_text(html.unescape(j.get("content") or ""))} for j in r.json()["jobs"]]


def lever_jobs(company):
    r = requests.get(f"https://api.lever.co/v0/postings/{company}?mode=json", headers=UA, timeout=30)
    r.raise_for_status()
    def desc(j):  # Lever's response already has the description
        parts = [j.get("descriptionPlain") or plain_text(j.get("description", ""))]
        for block in j.get("lists") or []:
            parts += [block.get("text", ""), plain_text(block.get("content", ""))]
        parts.append(j.get("additionalPlain") or plain_text(j.get("additional", "")))
        return "\n".join(p for p in parts if p)
    return [{"title": j["text"], "location": j.get("categories", {}).get("location", ""),
             "posted": "", "url": j["hostedUrl"], "desc": desc(j)} for j in r.json()]


def linkedin_jobs(query, s, limit=None):
    """LinkedIn search via Apify (logged out, never touches the user's account). Needs APIFY_TOKEN."""
    from apify_client import ApifyClient
    client = ApifyClient(os.environ["APIFY_TOKEN"])
    window = {"day": "r86400", "week": "r604800", "month": "r2592000"}[s.get("date_posted", "week")]
    run_input = {
        "keywords": query, "location": s.get("linkedin_location", "United States"),
        "datePosted": window, "limit": limit or s.get("max_per_query", 100),
    }
    actor = client.actor("valig/linkedin-jobs-scraper")
    if s.get("apify_build"):
        run = actor.call(run_input=run_input, build=s["apify_build"])
    else:
        run = actor.call(run_input=run_input)
    ds = run["defaultDatasetId"] if isinstance(run, dict) else (
        getattr(run, "default_dataset_id", None) or getattr(run, "defaultDatasetId"))
    items = []
    for j in client.dataset(ds).iterate_items():
        if not isinstance(j, dict):
            try:
                j = j.model_dump(by_alias=True) if hasattr(j, "model_dump") else dict(j)
            except (TypeError, ValueError):
                j = {}
        items.append(j)

    def present(value):
        return isinstance(value, str) and bool(value.strip())

    def first_present(item, *keys):
        return next((item.get(key) for key in keys if present(item.get(key))), None)

    def complete(item):
        return (present(first_present(item, "title"))
                and present(first_present(item, "companyName", "company"))
                and present(first_present(item, "applyUrl", "url", "link"))
                and present(first_present(item, "postedDate", "date")))

    incomplete = sum(not complete(item) for item in items)
    if items and incomplete * 2 > len(items):
        raise ApifyShapeChanged(len(items))

    out = []
    for j in items:
        out.append({
            "firm": first_present(j, "companyName", "company") or "",
            "title": j.get("title", ""),
            "location": j.get("location", ""),
            "posted": (first_present(j, "postedDate", "date") or "")[:10],
            "url": first_present(j, "applyUrl", "url", "link") or "",
            "desc": j.get("description", "") or "",
            "notes": "LinkedIn Easy Apply" if "EASY" in str(j.get("applyType", "")).upper() else "",
        })
    return out


JOB_SCHEMA = {"type": "object", "properties": {"jobs": {"type": "array", "items": {"type": "object", "properties": {
    "title": {"type": "string"}, "location": {"type": "string"}, "url": {"type": "string"}}}}}}


def careers_page_jobs(url):
    """Any custom careers page (PE firms, boutiques) read by Firecrawl. Needs FIRECRAWL_API_KEY."""
    r = requests.post("https://api.firecrawl.dev/v2/scrape", timeout=120,
                      headers={"Authorization": f"Bearer {os.environ['FIRECRAWL_API_KEY']}"},
                      json={"url": url, "formats": [{"type": "json", "schema": JOB_SCHEMA,
                            "prompt": "List every open job or internship posting on this page with its title, "
                                      "location and the full URL of its posting or application page."}]})
    r.raise_for_status()
    jobs = ((r.json().get("data") or {}).get("json") or {}).get("jobs") or []
    return [{"title": j.get("title", ""), "location": j.get("location", ""), "posted": "",
             "url": j.get("url") or url, "desc": ""} for j in jobs]


def keep(job, s):
    t, d = job["title"], job.get("desc", "")
    # with eligibility settings, a role needs no year or "intern" in its title: eligibility.py
    # reads the whole posting instead
    if not s.get("eligibility"):
        if not re.search(s["title_any_of"], t, re.I):
            return None
        if not re.search(s["year"], f"{t} {d[:3000]}"):
            return None
    locs = s.get("locations") or []
    if locs and not any(l.lower() in job["location"].lower() for l in locs):
        return None
    return categorize(t, d, s) if profile_settings(s) else categorize(t, d)


def profile_columns(job, s, status):
    """(status, extra tracker columns) for a new row. Empty unless firms.yaml asks for them."""
    extra = {}
    if "relevance_tiers" in s:
        extra["relevance_tier"] = tier(job["title"], s)
    if s.get("eligibility"):
        extra.update(eligibility.assess(job["title"], job.get("desc", ""), s["eligibility"]))
        # never straight into the apply queue, whatever profile.yaml says
        status = "ineligible" if extra["eligibility"] == "ineligible" else "review"
    if s.get("dedupe"):
        req = dedupe.requisition(job["url"])
        extra["req_id"] = req[1] if req else ""
        extra["canonical_url"] = dedupe.canonical_url(job["url"])
    return status, extra


def fetch_all(cfg):
    """Every posting from LinkedIn + the listed firms, as (jobs, firm_name) batches."""
    s = cfg["search"]
    batches = []
    if os.environ.get("APIFY_TOKEN"):
        left = s.get("max_linkedin_results")  # optional cap on paid LinkedIn results for the whole run
        run_spent = 0.0
        month = utc_month()
        monthly_cap = optional_cap(s, "apify_max_usd_per_month")
        spend_path = paths.DATA_ROOT / "apify_spend.json"
        try:
            month_spent = read_month_spend(spend_path, month) if monthly_cap is not None else 0.0
            spend_error = None
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as e:
            month_spent = 0.0
            spend_error = e
        for q in s.get("search_queries", []):
            limit = int(s.get("max_per_query", 100))
            if left is not None:
                if left <= 0:
                    print(f"  LinkedIn '{q}': not run (max_linkedin_results reached)")
                    continue
                limit = min(limit, int(left))
            projected = projected_apify_cost(s, limit)
            reason = apify_cap_reason(s, projected, run_spent, month_spent, spend_error)
            if reason:
                print(f"  LinkedIn '{q}': not run ({reason})")
                continue

            # Reserve before the request. A failed call is ambiguous, so its reservation stays
            # charged for the rest of this run and in the monthly ledger.
            run_spent += projected
            if monthly_cap is not None:
                month_spent += projected
                try:
                    write_month_spend(spend_path, month, month_spent)
                except (OSError, ValueError, TypeError) as e:
                    print(f"  LinkedIn '{q}': not run (couldn't reserve monthly Apify spend: {e})")
                    month_spent -= projected
                    run_spent -= projected
                    spend_error = e
                    continue
            try:
                found = linkedin_jobs(q, s, limit)
            except ApifyShapeChanged as e:
                actual = actual_apify_cost(s, e.item_count)
                run_spent += actual - projected
                if left is not None:
                    left -= e.item_count
                if monthly_cap is not None:
                    month_spent += actual - projected
                    try:
                        write_month_spend(spend_path, month, month_spent)
                    except (OSError, ValueError, TypeError) as write_error:
                        print(f"  WARNING: couldn't reconcile monthly Apify spend: {write_error}")
                print(f"  LinkedIn '{q}': LinkedIn search results changed shape; nothing was added")
                continue
            except Exception as e:
                print(f"  LinkedIn '{q}': failed ({e})")
                continue

            actual = actual_apify_cost(s, len(found))
            run_spent += actual - projected
            if monthly_cap is not None:
                month_spent += actual - projected
                try:
                    write_month_spend(spend_path, month, month_spent)
                except (OSError, ValueError, TypeError) as e:
                    print(f"  WARNING: couldn't reconcile monthly Apify spend: {e}")
            if left is not None:
                left -= len(found)
            batches.append((f"LinkedIn '{q}'", found, ""))
    else:
        print("  (no APIFY_TOKEN set, skipping LinkedIn search)")

    for firm in cfg.get("firms") or []:
        name = firm["name"]
        try:
            if "workday" in firm:
                cap = int(s.get("workday_max_results", 200))
                jobs = [j for q in firm.get("queries") or s["queries"] for j in workday_jobs(firm["workday"], q, cap)]
            elif "greenhouse" in firm:
                jobs = greenhouse_jobs(firm["greenhouse"])
            elif "lever" in firm:
                jobs = lever_jobs(firm["lever"])
            elif "careers_page" in firm:
                if not os.environ.get("FIRECRAWL_API_KEY"):
                    continue
                jobs = careers_page_jobs(firm["careers_page"])
            else:
                continue
        except Exception as e:
            print(f"  {name}: failed ({e})")
            continue
        batches.append((name, jobs, name))
    return batches


def status_for_new_rows(person):
    """"review" if this person requires approval, or if their profile can't be read to find out."""
    if not person.profile.exists():
        return "new"
    try:
        prof = yaml.safe_load(person.profile.read_text(encoding="utf-8")) or {}
        if not isinstance(prof, dict):
            raise ValueError("it isn't a list of key: value lines")
        return "review" if approval.required(prof) else "new"
    except (OSError, ValueError, yaml.YAMLError) as e:
        print(f"WARNING: couldn't read {person.profile}: {' '.join(str(e).split())}\n"
              f"WARNING: new jobs for {person.label()} are marked 'review' (not 'new') for this run.")
        return "review"


MAX_DESCRIPTION_BYTES = 200 * 1024


def save_description(folder, url, text):
    """Keep a new posting's text at <folder>/descriptions/<sha1 of canonical url, 16 hex>.txt (first line the
    job link, then the text; the eligibility_recheck.py --text-dir format) so a later re-check can read it.
    Nothing is written for empty text, a bigger existing file is kept, and a failure never stops a search."""
    try:
        text = (text or "").strip()
        if not text or not (url or "").strip():
            return None
        canon = dedupe.canonical_url(url)
        data = (canon + "\n" + text).encode("utf-8")[:MAX_DESCRIPTION_BYTES]
        data = data.decode("utf-8", errors="ignore").encode("utf-8")  # cut on a character boundary
        folder = Path(folder) / "descriptions"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = folder / (hashlib.sha1(canon.encode("utf-8")).hexdigest()[:16] + ".txt")
        if path.exists() and path.stat().st_size > len(data):
            return path
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return path
    except Exception:
        return None


def print_summary(checked, added, buckets, by_status, flagged, extras):
    """Every posting checked lands in exactly one bucket; print the buckets so they add up."""
    parts = [f"{added} added"]
    for key, word in (("seen", "already in the tracker (or earlier in this run)"), ("not a match", "not a match"),
                      ("duplicate", "duplicates"), ("removed", "removed by you"), ("no link", "no link")):
        if buckets.get(key):
            parts.append(f"{buckets[key]} {word}")
    print(f"  {checked} postings checked = " + " + ".join(parts))
    if added:
        split = ", ".join(f"{v} {k}" for k, v in sorted(by_status.items(), key=lambda kv: (("new", "review", "ineligible").index(kv[0])
                                                                           if kv[0] in ("new", "review", "ineligible") else 3, kv[0])))
        print(f"  Added: {split} ({flagged} flagged as possible duplicates)")
    if extras:
        print("  " + ", ".join(f"{k}: {v}" for k, v in sorted(extras.items())))
    if added + sum(buckets.values()) != checked or sum(by_status.values()) != added:
        print("  warning: the counts above do not add up; the tracker file itself is not affected")


def add_to_tracker(person, batches, s):
    pid = person.run_holder()
    if pid:
        # apply.py holds the whole tracker in memory and rewrites it, so rows added now would be lost
        print(f"  skipped: an apply run is going for {person.label()} (pid {pid}). Run find_jobs again after it ends.")
        return
    first_status = status_for_new_rows(person)
    rows = load_rows(person.tracker)
    seen = {r["url"] for r in rows}
    gone = removed.load(Path(person.tracker).parent)  # jobs the person removed in the web app stay out
    gone_urls = {j["url"] for j in gone} - seen  # a link still in the tracker counts as in the tracker
    seen |= gone_urls
    has_ats = ats.tracked(rows)  # T50: only a tracker that already has the column gets it filled in
    new = 0
    tally = {}
    checked = 0
    buckets = {"no link": 0, "seen": 0, "not a match": 0, "removed": 0, "duplicate": 0}
    by_status = {}
    flagged = 0
    tagged = {}  # M1: class year / sponsorship tags, saved beside the tracker (never in it)
    # Workday lists come without descriptions. Eligibility needs one, so fetch it (free public JSON),
    # at most this many per run
    budget = int(s.get("max_detail_fetches", 100)) if s.get("eligibility") else 0
    for label, jobs, firm_name in batches:
        added = 0
        for j in jobs:
            checked += 1
            if not j["url"]:
                buckets["no link"] += 1
                continue
            if j["url"] in gone_urls:  # removed in the web app under this very link
                buckets["removed"] += 1
                continue
            if j["url"] in seen:
                buckets["seen"] += 1
                continue
            if j.get("_detail") and not j.get("desc") and budget > 0:
                budget -= 1
                try:
                    j["desc"] = workday_detail(j["_detail"])
                except Exception as e:
                    print(f"  couldn't read the description of {j['url']} ({e})")
            elif j.get("_detail") and not j.get("desc") and s.get("eligibility"):
                tally["descriptions not fetched (max_detail_fetches)"] = \
                    tally.get("descriptions not fetched (max_detail_fetches)", 0) + 1
            desk = keep(j, s)
            if not desk:
                buckets["not a match"] += 1
                continue
            if gone and dedupe.match({**j, "firm": j.get("firm") or firm_name}, gone)[0]:  # same job, or same firm + title + place
                buckets["removed"] += 1
                continue
            flag = ""
            if s.get("dedupe"):
                kind, other = dedupe.match({**j, "firm": j.get("firm") or firm_name}, rows, broad=True)
                if kind == "same":
                    buckets["duplicate"] += 1
                    continue
                if kind == "possible":
                    flag = f"possible duplicate of {other['url']}"
                    flagged += 1
            seen.add(j["url"])
            status, extra = profile_columns(j, s, first_status)
            if flag and status == "new":
                status = "review"
            by_status[status] = by_status.get(status, 0) + 1
            closes = deadlines.find_close_date(j.get("desc") or "", j.get("posted") or "")  # T41
            save_description(Path(person.tracker).parent, j["url"], j.get("desc"))
            tagged[j["url"]] = job_tags.tags(j.get("title") or "", j.get("desc") or "")
            j = {k: v for k, v in j.items() if k not in ("desc", "_detail")}
            rows.append({**j, "firm": j.get("firm") or firm_name, "desk": desk, "status": status,
                         "notes": " ".join(x for x in (j.get("notes", ""), flag) if x),
                         "found": date.today().isoformat(), **extra, **({"closes": closes} if closes else {})})
            if has_ats:
                rows[-1]["ats"] = ats.for_row(rows[-1])
            added += 1
        new += added
        print(f"  {label}: {added} new")
    save_rows(rows, person.tracker)
    try:
        job_tags.save_many(Path(person.tracker).parent, tagged)
    except Exception as e:  # tags are a hint; never fail a search over them
        print(f"  couldn't save job tags ({e})")
    print_summary(checked, new, buckets, by_status, flagged, tally)
    print(f"{new} new postings added to {_display_path(person.tracker)}")


PRICE_PER_1000 = 0.40  # valig/linkedin-jobs-scraper list price, Nov 2026 ("$0.4/1K jobs"; from $0.28 on paid plans)


def _display_path(path):
    """Show paths relative to the writable data directory in release builds."""
    try:
        return path.relative_to(paths.DATA_ROOT)
    except ValueError:
        return path


class ApifyShapeChanged(Exception):
    def __init__(self, item_count):
        self.item_count = item_count


def optional_cap(search, key):
    value = search.get(key)
    return None if value is None else float(value)


def apify_price(search):
    return float(search.get("apify_price_per_1000", PRICE_PER_1000))


def projected_apify_cost(search, limit):
    """Maximum price for one query, using the same per-result estimate as --estimate."""
    return round(max(0, int(limit)) * apify_price(search) / 1000, 8)


def actual_apify_cost(search, item_count):
    return projected_apify_cost(search, item_count)


def utc_month():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def read_month_spend(path, month):
    if not path.exists():
        return 0.0
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("months", {}), dict):
        raise ValueError("invalid spend log format")
    return float(data.get("months", {}).get(month, 0.0))


def write_month_spend(path, month, amount):
    months = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("months", {}), dict):
            raise ValueError("invalid spend log format")
        months = data.get("months", {})
    months[month] = round(max(0.0, amount), 8)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({"months": months}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def apify_cap_reason(search, projected, run_spent, month_spent, spend_error=None):
    run_cap = optional_cap(search, "apify_max_usd_per_run")
    month_cap = optional_cap(search, "apify_max_usd_per_month")
    if month_cap is not None and spend_error is not None:
        return "monthly Apify spend is unavailable; check apify_spend.json"
    if run_cap is not None and run_spent + projected > run_cap + 1e-9:
        return f"apify_max_usd_per_run ${run_cap:.2f} would be exceeded"
    if month_cap is not None and month_spent + projected > month_cap + 1e-9:
        return f"apify_max_usd_per_month ${month_cap:.2f} would be exceeded"
    return None


def estimate_apify_plan(search, month_spent=0.0, spend_error=None):
    """Conservative no-network plan: assume each planned query returns its full limit."""
    left = search.get("max_linkedin_results")
    run_spent = month_cost = 0.0
    planned, skipped = [], []
    for query in search.get("search_queries", []):
        limit = int(search.get("max_per_query", 100))
        if left is not None:
            if left <= 0:
                skipped.append((query, "max_linkedin_results reached"))
                continue
            limit = min(limit, int(left))
        projected = projected_apify_cost(search, limit)
        reason = apify_cap_reason(search, projected, run_spent, month_spent + month_cost, spend_error)
        if reason:
            skipped.append((query, reason))
            continue
        planned.append((query, limit))
        run_spent += projected
        month_cost += projected
        if left is not None:
            left -= limit
    return planned, skipped


def estimate(cfg):
    """What a run would search and the most it could cost. Calls nothing."""
    s = cfg["search"]
    price = apify_price(s)
    queries = s.get("search_queries", [])
    per = int(s.get("max_per_query", 100))
    most = len(queries) * per
    if s.get("max_linkedin_results") is not None:
        most = min(most, int(s["max_linkedin_results"]))
    caps_configured = s.get("apify_max_usd_per_run") is not None or s.get("apify_max_usd_per_month") is not None
    skipped = []
    if caps_configured:
        spend_error = None
        month_spent = 0.0
        if s.get("apify_max_usd_per_month") is not None:
            try:
                month_spent = read_month_spend(paths.DATA_ROOT / "apify_spend.json", utc_month())
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as e:
                spend_error = e
        planned, skipped = estimate_apify_plan(s, month_spent, spend_error)
        most = sum(limit for _, limit in planned)
    firms = cfg.get("firms") or []
    kinds = {k: sum(1 for f in firms if k in f) for k in ("workday", "greenhouse", "lever", "careers_page")}
    print(f"  LinkedIn: {len(queries)} queries x up to {per} results, window '{s.get('date_posted', 'week')}'"
          f" = at most {most} results, about ${most * price / 1000:.2f} at ${price}/1000")
    for query, reason in skipped:
        print(f"    LinkedIn '{query}': skipped ({reason})")
    print(f"  Firm sites (free): {kinds['workday']} Workday, {kinds['greenhouse']} Greenhouse, {kinds['lever']} Lever;"
          f" {kinds['careers_page']} careers pages via Firecrawl (paid per page)")


def search_summary(cfg, batches):
    """After a search: how many results each source gave, and how many no other LinkedIn query found."""
    s = cfg["search"]
    price = float(s.get("apify_price_per_1000", PRICE_PER_1000))
    linked = [(label, jobs) for label, jobs, firm in batches if label.startswith("LinkedIn")]
    owners = {}
    for label, jobs in linked:
        for j in jobs:
            owners.setdefault(dedupe.canonical_url(j.get("url")), set()).add(label)
    total = sum(len(jobs) for _, jobs in linked)
    print("\n--- search summary ---")
    if linked:
        print(f"  LinkedIn: {total} results, {len(owners)} unique, {total - len(owners)} repeats, "
              f"about ${total * price / 1000:.2f}")
        for label, jobs in linked:
            only = sum(1 for j in {dedupe.canonical_url(x.get('url')) for x in jobs} if owners.get(j) == {label})
            print(f"    {label}: {len(jobs)} results, {only} found by no other query")
    for label, jobs, firm in batches:
        if firm:
            print(f"  {label}: {len(jobs)} postings")


def main():
    # People who share a firms.yaml share one search (one Apify bill), each gets their own tracker rows.
    groups = {}
    for person in paths.EVERYONE:
        groups.setdefault(person.firms, []).append(person)
    if not groups:
        print("No profiles yet. Create one with: python new_profile.py NAME")
    plan_only = "--estimate" in sys.argv
    for firms_file, people in groups.items():
        cfg = yaml.safe_load(open(firms_file, encoding="utf-8"))
        print(f"Searching with {_display_path(firms_file)} for: {', '.join(p.label() for p in people)}")
        if plan_only:
            estimate(cfg)
            continue
        batches = fetch_all(cfg)
        for person in people:
            print(f"\n[{person.label()}]")
            add_to_tracker(person, batches, cfg["search"])
        search_summary(cfg, batches)


if __name__ == "__main__":
    main()

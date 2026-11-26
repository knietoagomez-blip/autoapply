"""Pull Summer 2027 postings from each firm's career site into tracker.csv.

Run daily:  python find_jobs.py
"""
import re
from datetime import date
from urllib.parse import urlparse

import requests
import os

import yaml

from envfile import load_secrets
load_secrets()

from classify import categorize
from tracker import load_rows, save_rows

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}


def workday_jobs(url, query):
    """Uses the public JSON search behind any *.myworkdayjobs.com career site."""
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
            })
        offset += 20
        if not posts or offset >= total or offset >= 200:
            return out


def greenhouse_jobs(token):
    r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", headers=UA, timeout=30)
    r.raise_for_status()
    return [{"title": j["title"], "location": (j.get("location") or {}).get("name", ""),
             "posted": j.get("updated_at", "")[:10], "url": j["absolute_url"]} for j in r.json()["jobs"]]


def lever_jobs(company):
    r = requests.get(f"https://api.lever.co/v0/postings/{company}?mode=json", headers=UA, timeout=30)
    r.raise_for_status()
    return [{"title": j["text"], "location": j.get("categories", {}).get("location", ""),
             "posted": "", "url": j["hostedUrl"]} for j in r.json()]


def linkedin_jobs(query, s):
    """LinkedIn search via Apify (logged out, never touches her account). Needs APIFY_TOKEN."""
    from apify_client import ApifyClient
    client = ApifyClient(os.environ["APIFY_TOKEN"])
    window = {"day": "r86400", "week": "r604800", "month": "r2592000"}[s.get("date_posted", "week")]
    run = client.actor("valig/linkedin-jobs-scraper").call(run_input={
        "keywords": query, "location": s.get("linkedin_location", "United States"),
        "datePosted": window, "limit": s.get("max_per_query", 100),
    })
    out = []
    ds = run["defaultDatasetId"] if isinstance(run, dict) else (
        getattr(run, "default_dataset_id", None) or getattr(run, "defaultDatasetId"))
    for j in client.dataset(ds).iterate_items():
        if not isinstance(j, dict):
            j = j.model_dump(by_alias=True) if hasattr(j, "model_dump") else dict(j)
        out.append({
            "firm": j.get("companyName", ""),
            "title": j.get("title", ""),
            "location": j.get("location", ""),
            "posted": (j.get("postedDate") or "")[:10],
            "url": j.get("applyUrl") or j.get("url", ""),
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
    if not re.search(s["title_any_of"], t, re.I):
        return None
    if not re.search(s["year"], f"{t} {d[:3000]}"):
        return None
    locs = s.get("locations") or []
    if locs and not any(l.lower() in job["location"].lower() for l in locs):
        return None
    return categorize(t, d)


def main():
    cfg = yaml.safe_load(open("firms.yaml", encoding="utf-8"))
    s = cfg["search"]
    rows = load_rows()
    seen = {r["url"] for r in rows}
    new = 0

    def add(jobs, firm_name):
        added = 0
        for j in jobs:
            if not j["url"] or j["url"] in seen:
                continue
            desk = keep(j, s)
            if not desk:
                continue
            seen.add(j["url"])
            j.pop("desc", None)
            rows.append({**j, "firm": j.get("firm") or firm_name, "desk": desk, "status": "new",
                         "notes": j.get("notes", ""), "found": date.today().isoformat()})
            added += 1
        return added

    if os.environ.get("APIFY_TOKEN"):
        for q in s.get("search_queries", []):
            try:
                n = add(linkedin_jobs(q, s), "")
                new += n
                print(f"  LinkedIn '{q}': {n} new")
            except Exception as e:
                print(f"  LinkedIn '{q}': failed ({e})")
    else:
        print("  (no APIFY_TOKEN set, skipping LinkedIn search)")

    for firm in cfg.get("firms") or []:
        name = firm["name"]
        try:
            if "workday" in firm:
                jobs = [j for q in s["queries"] for j in workday_jobs(firm["workday"], q)]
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
        n = add(jobs, name)
        new += n
        print(f"  {name}: {n} new")

    save_rows(rows)
    print(f"\n{new} new postings added to tracker.csv")


if __name__ == "__main__":
    main()

"""Is this posting already in the tracker? Used when firms.yaml has  search: dedupe: true.

    same      same cleaned-up URL, or same requisition ID at the same employer system: skip it
    possible  same employer, title and location, with nothing proving it's one requisition:
              keep it and flag it for a person to check
Two different requisition IDs from the same system are always different jobs.
"""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import listing_sites

# Only parameters that never pick which job is shown. Anything unknown is kept.
# (LinkedIn job links drop their whole query below, which covers trk, refId and trackingId.)
TRACKING = re.compile(r"utm_\w+|gclid|fbclid|msclkid|mc_cid|mc_eid|li_fat_id|_hsenc|_hsmi", re.I)


def canonical_url(url):
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return url
    host = parts.netloc.lower().removeprefix("www.")
    path = re.sub(r"/{2,}", "/", parts.path).rstrip("/")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING.fullmatch(k)]
    fragment = "" if parts.fragment.lower() == "apply" else parts.fragment  # "#job-12" may pick a job
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        m = re.search(r"/jobs/view/(?:[^/]*?-)?(\d{6,})$", path)
        if m:
            return f"https://linkedin.com/jobs/view/{m[1]}"
    if re.search(r"(^|\.)myworkday(jobs|site)\.com$", host):
        path = re.sub(r"^/[a-z]{2}-[A-Z]{2}(?=/)", "", path)
        path = re.sub(r"/apply(/.*)?$", "", path)
        query = [(k, v) for k, v in query if k.lower() != "source"]
    return urlunsplit(("https", host, path, urlencode(sorted(query)), fragment))


def requisition(url):
    """(employer system, requisition ID) read from a known job-site URL, or None.
    LinkedIn's number is LinkedIn's own, not the employer's, so it doesn't count."""
    parts = urlsplit(canonical_url(url))
    host, path, query = parts.netloc, parts.path, dict(parse_qsl(parts.query))
    if re.search(r"myworkday(jobs|site)\.com$", host):
        m = re.search(r"/job/.*_((?:[A-Za-z]{1,5}[-_]?)?\d{3,}(?:-\d+)?[A-Za-z]?)$", path)
        if not m:
            return None
        found = m[1].upper()
        # "R123456-1" is a second posting of R123456. In "2025-12" or "R_2025-12" the ending is part
        # of the ID, so only strip it after a lettered ID whose number isn't a year.
        copy = re.fullmatch(r"([A-Z]{1,5}[-_]?(?!20\d\d-)\d{4,})-[1-9]", found)
        return f"workday:{host.split('.')[0]}", copy[1] if copy else found
    if query.get("gh_jid", "").isdigit():
        return "greenhouse", query["gh_jid"]
    if host.endswith("greenhouse.io"):
        m = re.search(r"/jobs/(\d{4,})", path)
        return ("greenhouse", m[1]) if m else None
    if host == "jobs.lever.co":
        m = re.match(r"/[^/]+/([0-9a-f]{8}-[0-9a-f-]{27})", path)
        return ("lever", m[1]) if m else None
    if host.endswith("icims.com"):
        m = re.search(r"/jobs/(\d+)(/|$)", path)
        return (f"icims:{host}", m[1]) if m else None
    if host.endswith("oraclecloud.com"):
        m = re.search(r"/job/(\d+)(/|$)", path)
        return (f"oracle:{host.split('.')[0]}", m[1]) if m else None
    return None


_SUFFIX = r"\b(inc|llc|l\.l\.c|lp|l\.p|ltd|plc|corp|corporation|company|co|group|holdings|n\.a|na|usa|us|ag|sa)\b"


def employer(name):
    n = re.sub(_SUFFIX, " ", (name or "").lower().replace("&", " and "))
    n = " ".join(re.sub(r"[^a-z0-9]+", " ", n).split())
    return re.sub(r"( and)+$", "", n)


def _plain(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower().replace("&", " and ")).split())


def _place(location):
    return _plain(re.sub(r",?\s*(united states( of america)?|usa)\s*$", "", location or "", flags=re.I))


def match(job, rows):
    """('same' | 'possible', the existing row) or (None, None)."""
    url = canonical_url(job.get("url"))
    req = requisition(job.get("url"))
    for r in rows:
        if canonical_url(r.get("url")) == url:
            return "same", r
        if req and requisition(r.get("url")) == req:
            return "same", r
    firm, title, place = employer(job.get("firm")), _plain(job.get("title")), _place(job.get("location"))
    if not firm or not title:
        return None, None
    for r in rows:
        if employer(r.get("firm")) != firm or _plain(r.get("title")) != title:
            continue
        other_place = _place(r.get("location"))
        if place and other_place and place != other_place:
            continue
        other = requisition(r.get("url"))
        if req and other and req[0] == other[0]:
            continue  # one system, two requisition IDs: two jobs
        return "possible", r
    return None, None


# ---------- reposts under another company name: flags for a person, never a match ----------

# Words that many different jobs share. A title needs 3 other words to count as specific.
_COMMON = {"the", "a", "an", "and", "of", "for", "in", "co", "op", "summer", "spring", "fall", "winter", "intern",
           "interns", "internship", "analyst", "program", "finance", "financial", "student", "undergraduate"}


def is_board(firm):
    return employer(firm) in {employer(n) for n in listing_sites.BOARD_NAMES}


def _specific(title):
    return len({w for w in _plain(title).split() if w not in _COMMON and not w.isdigit()}) >= 3


def repost(job, rows):
    """The rows from OTHER companies that look like this same posting. match() and already_handled() don't
    use this: it never skips, merges or changes anything.

    Same title and, either
      one side is a known job board and the places are the same (or one is blank and the title is specific), or
      the title is specific and both places are given and the same."""
    firm, title, place = employer(job.get("firm")), _plain(job.get("title")), _place(job.get("location"))
    if not firm or not title:
        return []
    req, board, specific = requisition(job.get("url")), is_board(job.get("firm")), _specific(job.get("title"))
    out = []
    for r in rows:
        if r is job or employer(r.get("firm")) in ("", firm) or _plain(r.get("title")) != title:
            continue
        other, their_place = requisition(r.get("url")), _place(r.get("location"))
        if req and other and req[0] == other[0] and req[1] != other[1]:
            continue  # one system, two requisition IDs: two jobs
        same_place = bool(place) and place == their_place
        if board or is_board(r.get("firm")):
            if not (same_place or (specific and not (place and their_place))):
                continue
        elif not (specific and same_place):
            continue
        out.append(r)
    return out


def same_job_rows(rows, url):
    """Every row that is this URL's job for certain, however its URL is written."""
    wanted, req = canonical_url(url), requisition(url)
    return [r for r in rows if canonical_url(r.get("url")) == wanted or (req and requisition(r.get("url")) == req)]


# statuses that mean a job got to the review page or further (apply.py's duplicate check at run time)
HANDLED = ("reviewed", "submitted", "submitted?", "check")


def already_handled(job, rows):
    """At run time, before applying: ('same' | 'possible', the other row) or (None, None).
    same      another row is this job for certain (cleaned URL or requisition ID) and is in HANDLED
    possible  another HANDLED row has the same employer and title (a multi-location posting is often one
              requisition). Different requisition IDs from one system are never a match. Once a person
              re-approves this row, the same other row doesn't flag it again (possible_duplicate_of)."""
    import protect  # local: protect imports this module
    others = [r for r in rows if r is not job and r.get("url") != job.get("url")
              and (r.get("status") in HANDLED or protect.own_block(r))]  # a rejection counts as handled too
    for r in same_job_rows(others, job.get("url")):
        return "same", r
    firm, title = employer(job.get("firm")), _plain(job.get("title"))
    if not firm or not title:
        return None, None
    req = requisition(job.get("url"))
    cleared = (job.get("possible_duplicate_of") or "").strip()
    despite = set((job.get("approved_despite") or "").split())  # overrides (several allowed): the only thing that clears a rejected / sent twin
    for r in others:
        if employer(r.get("firm")) != firm or _plain(r.get("title")) != title:
            continue
        other = requisition(r.get("url"))
        if req and other and req[0] == other[0]:
            continue  # one system, two requisition IDs: two jobs
        if r.get("url") in despite:
            continue
        if cleared and r.get("url") == cleared and not protect.rejected(r):
            continue
        return "possible", r
    return None, None

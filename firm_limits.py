"""T21: application limits per firm. Does not import paths.py.

profile.yaml:
  firm_limits:
    "Goldman Sachs": 4      # at most 4 applications sent to this firm

A firm in the tracker counts when its name starts with the limit's name, ignoring case, punctuation and
words like Inc / LLC / & Co ("Goldman Sachs & Co. LLC" counts for "Goldman Sachs"). Sent = submitted,
submitted? or check, or a row flagged interviewing. No firm_limits = nothing changes.
"""
import re

SENT = ("submitted", "submitted?", "check")
_SUFFIX = re.compile(r"\b(inc|incorporated|llc|llp|lp|ltd|plc|corp|corporation|co|company|group|the|and)\b")


def norm(name):
    t = re.sub(r"[^a-z0-9 ]", " ", str(name or "").casefold().replace("&", " and "))
    return " ".join(_SUFFIX.sub(" ", t).split())


def limits(profile):
    """{normalized firm: (name as written, max)} from profile.yaml; bad values raise ValueError."""
    raw = (profile or {}).get("firm_limits") or {}
    if not isinstance(raw, dict):
        raise ValueError("firm_limits in profile.yaml must be a list of  \"Firm name\": number  lines.")
    out = {}
    for firm, n in raw.items():
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise ValueError(f"firm_limits: {firm!r} needs a whole number, not {n!r}.")
        if norm(firm):
            out[norm(firm)] = (str(firm), n)
    return out


def limit_for(firm, table):
    """(name as written, max) of the limit this firm falls under, or None. Longest name wins."""
    f = norm(firm)
    if not f:
        return None
    hits = [k for k in table if f == k or f.startswith(k + " ")]
    return table[max(hits, key=len)] if hits else None


def sent(row):
    return row.get("status") in SENT or str(row.get("interviewing", "")).strip().lower() == "yes"


def count(firm, rows, table):
    """Applications already sent to the firm group this firm belongs to."""
    hit = limit_for(firm, table)
    if hit is None:
        return 0
    key = norm(hit[0])
    return sum(1 for r in rows if sent(r) and limit_for(r.get("firm"), table) is not None
               and norm(limit_for(r.get("firm"), table)[0]) == key)


def refusal(job, rows, profile):
    """Why this job is over its firm's limit, or None."""
    table = limits(profile)
    hit = limit_for(job.get("firm"), table) if table else None
    if hit is None:
        return None
    name, cap = hit
    done = count(job.get("firm"), [r for r in rows if r.get("url") != job.get("url")], table)
    if done >= cap:
        return f"firm limit: {done} of {cap} already sent to {name}"
    return None

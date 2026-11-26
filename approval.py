"""The approval safeguard, on when profile.yaml has  require_approval: true

A job can be applied to only when EVERY tracker row with that exact URL
  1. has a status allowed for the way the run was started (ALLOWED below),
  2. has approved_at filled in (only the web app's Approve button writes it), and
  3. is not a full-time, rotational or unrecognised kind of job (those stay manual).
It is also refused when the same job (cleaned-up URL or requisition ID) is already submitted,
submitted? or check under any other URL.
A URL that isn't in the tracker is refused. Does not import paths.py (web.py uses this too).
"""
from datetime import datetime

import dedupe

ALLOWED = {
    "batch": ("new",),                # apply.py, "Apply to next 5"
    "retry": ("retry_later",),        # apply.py --retry, the web Retry button
    "url": ("new", "retry_later"),    # apply.py URL..., web single and selected Apply
}
# values of the job_kind column. "unknown" could be full-time, so it stays manual too.
MANUAL_KINDS = ("full_time", "rotational", "unknown")

# Approve works from these. Not from ineligible (move it to review first) or anything possibly sent.
APPROVABLE = ("review", "new", "skipped", "retry_later", "reviewed", "manual", "error", "stuck")
MARKS = ("review", "ineligible", "skipped")
SENT = ("submitted", "submitted?", "check")  # bulk actions never touch these


def required(profile):
    """True/False for the setting. Anything unclear stops, rather than counting as off."""
    value = (profile or {}).get("require_approval")
    if value is None or value is False:
        return False
    if value is True:
        return True
    raise ValueError(f"require_approval in profile.yaml must be true or false, not {value!r}.")


def refusal(rows, url, mode):
    """None if this URL may be applied to, otherwise the reason it may not."""
    matches = [r for r in rows if r.get("url") == url]
    if not url or not matches:
        return "not in your tracker (add and approve it first)"
    for r in dedupe.same_job_rows(rows, url):
        if r.get("status") in SENT:
            return f"this job is already '{r.get('status')}' under another URL"
    for r in matches:
        if r.get("status") not in ALLOWED[mode]:
            return f"status is '{r.get('status')}'"
        if not (r.get("approved_at") or "").strip():
            return "not approved"
        if (r.get("job_kind") or "").strip().lower() in MANUAL_KINDS:
            return "full-time, rotational and unrecognised job types are applied to by hand for now"
    return None


def select(rows, mode, urls=None):
    """(jobs that may run, [(url, reason) for refused URLs]). One job per URL."""
    jobs, refused, seen = [], [], set()
    for url in urls if urls is not None else [r.get("url") for r in rows if r.get("status") in ALLOWED[mode]]:
        if url in seen:
            continue
        seen.add(url)
        why = refusal(rows, url, mode)
        if why:
            refused.append((url, why))
        else:
            jobs.append(next(r for r in rows if r.get("url") == url))
    return jobs, refused


def _change(rows, urls, allowed, update):
    done, refused = [], []
    for url in dict.fromkeys(urls):
        matches = [r for r in rows if r.get("url") == url]
        bad = next((r for r in matches if not allowed(r.get("status"))), None)
        if not url or not matches:
            refused.append((url, "not in the tracker"))
        elif bad:
            refused.append((url, f"status is '{bad.get('status')}'"))
        else:
            for r in matches:
                r.update(update)
            done.append(url)
    return done, refused


def approve(rows, urls):
    """status new + approved_at. Changes rows in place; returns (approved, refused)."""
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    return _change(rows, urls, lambda s: s in APPROVABLE, {"status": "new", "approved_at": stamp})


def mark(rows, urls, status):
    """Bulk move to review / ineligible / skipped. Always removes approval."""
    if status not in MARKS:
        raise ValueError("Unknown status")
    return _change(rows, urls, lambda s: s not in SENT, {"status": status, "approved_at": ""})

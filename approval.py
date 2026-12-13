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
import protect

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
# A refusal that starts with this can be approved again with override=True (the page asks first).
OVERRIDE_PREFIX = "needs override: "


def required(profile):
    """True/False for the setting. Anything unclear stops, rather than counting as off."""
    value = (profile or {}).get("require_approval")
    if value is None or value is False:
        return False
    if value is True:
        return True
    raise ValueError(f"require_approval in profile.yaml must be true or false, not {value!r}.")


def refusal(rows, url, mode, sent_urls=()):
    """None if this URL may be applied to, otherwise the reason it may not."""
    matches = [r for r in rows if r.get("url") == url]
    if not url or not matches:
        return "not in your tracker (add and approve it first)"
    for r in dedupe.same_job_rows(rows, url):
        if r.get("status") in SENT:
            return f"this job is already '{r.get('status')}' under another URL"
    for r in matches:  # rejected / sent history, in every mode
        why = protect.history_block(r, rows, sent_urls)
        if why and r.get("status") not in SENT:
            return why
    for r in matches:  # an unresolved rejected twin needs a fresh approval with override
        why = protect.twin_refusal(r, rows, sent_urls) if r.get("status") not in SENT else None
        if why:
            return OVERRIDE_PREFIX + why
    for r in matches:
        if r.get("status") not in ALLOWED[mode]:
            return f"status is '{r.get('status')}'"
        if not (r.get("approved_at") or "").strip():
            return "not approved"
        if (r.get("job_kind") or "").strip().lower() in MANUAL_KINDS:
            return "full-time, rotational and unrecognised job types are applied to by hand for now"
    return None


def select(rows, mode, urls=None, sent_urls=()):
    """(jobs that may run, [(url, reason) for refused URLs]). One job per URL."""
    jobs, refused, seen = [], [], set()
    for url in urls if urls is not None else [r.get("url") for r in rows if r.get("status") in ALLOWED[mode]]:
        if url in seen:
            continue
        seen.add(url)
        why = refusal(rows, url, mode, sent_urls)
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


def approve(rows, urls, override=False, sent_urls=()):
    """status new + approved_at. Changes rows in place; returns (approved, refused).
    Never for a job you were rejected from or already sent. A skipped row, or one that may be the same job
    as a rejected / sent row, needs override=True (reasons start with OVERRIDE_PREFIX)."""
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    done, refused = [], []
    for url in dict.fromkeys(urls):
        matches = [r for r in rows if r.get("url") == url]
        bad = next((r for r in matches if r.get("status") not in APPROVABLE), None)
        if not url or not matches:
            refused.append((url, "not in the tracker"))
            continue
        if bad:
            refused.append((url, f"status is '{bad.get('status')}'"))
            continue
        why = next((w for w in (protect.history_block(r, rows, sent_urls) for r in matches) if w), None)
        if why:
            refused.append((url, why))
            continue
        twins = [t for r in matches for t in protect.possible_twins(r, rows, sent_urls)]
        twin = twins[0] if twins else None
        if not override:
            if any(r.get("status") == "skipped" for r in matches):
                refused.append((url, OVERRIDE_PREFIX + "skipped: approve again with override"))
                continue
            if twin:
                refused.append((url, OVERRIDE_PREFIX + "may be the same job as " + twin.get("url", "")
                                + " (" + (protect.own_block(twin, sent_urls) or "") + ")"))
                continue
        for r in matches:
            r.update({"status": "new", "approved_at": stamp})
            if twins:  # the override (all current twins at once), kept apart from possible_duplicate_of
                known = (r.get("approved_despite") or "").split()
                r["approved_despite"] = " ".join(dict.fromkeys(known + [t.get("url", "") for t in twins if t.get("url")]))
        done.append(url)
    return done, refused


def mark(rows, urls, status):
    """Bulk move to review / ineligible / skipped. Always removes approval."""
    if status not in MARKS:
        raise ValueError("Unknown status")
    return _change(rows, urls, lambda s: s not in SENT, {"status": status, "approved_at": ""})

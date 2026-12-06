"""Protect application history: a job you were rejected from, or already sent, is not applied to again.

Matched by requisition (same cleaned-up URL or same requisition ID), never by firm name alone.
  own_block         this row itself says rejected / sent
  history_block     own_block, or any other row for the same job says so (hard refusal)
  possible_history  another row at the same employer with the same title says so (needs an override)
Stdlib + dedupe only. Does not import paths.py (web.py uses this too).
"""
import re

import dedupe

SENT = ("submitted", "submitted?", "check")  # same as approval.SENT (approval imports this module)

# The ONE wording for "the firm said no", used for notes, status cells and email outcomes (gate, dedupe,
# importer, tracker_review). "declined" counts only when the employer declines ("application declined",
# "declined by", "declined my application"), never "I declined the offer / the interview". "Position filled"
# is not a rejection. Negations ("not rejected", "never rejected", "no rejection") don't count.
_REJECTION = re.compile(
    r"(?<![a-z])(?<!not )(?<!never )(?<!no )("
    r"reject\w*|denied|not selected|not moving (?:forward|on)|unsuccessful|turned down"
    r"|no longer under consideration"
    r"|application declined|declined by|declined (?:my|your) application"
    r")(?![a-z])", re.I)
REJECTED_NOTE = _REJECTION  # same matcher, kept under its old name

_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
# the person's own refusals, not the firm's
_FIRST_PERSON = re.compile(r"\bI\s+(?:turned down|declined)\b|\bturned down the offer\b"
                           r"|\bdeclined the (?:offer|interview)\b"
                           r"|\b(?:I\s+am|I['\u2019]m|we\s+are|we['\u2019]re)\s+not\s+moving\s+(?:forward|on)\b", re.I)
# the shapes tracker_review.py / importer.py record in the machine notes column
_RECORDED = re.compile(
    r"(?i:(?<!not )(?<!never )(?<!no )\brejected)\s+(?:on\s+)?(?:\d{4}-\d{2}-\d{2}|[A-Z][a-z]{2}\w*\.?\s+\d{1,2})"
    r"|(?i:\b(?:status|outcome):\s*rejected\b)")
# "applied 2026-10-24, declined (confirmed by Gmail)": tracker_review.py's note for a confirmed application.
# Proof it was sent, whatever the outcome word; the word (same set as tracker_review.REJECTED) says if it was a no.
_SENT_NOTE = re.compile(r"(?<!not )\bapplied\s+[^,()|]{1,30}?(?:\s*,\s*([^|]*?))?\s*\(confirmed by gmail\)"
                        r"|\bconfirmed by gmail\s+(?:\d{4}-\d{2}-\d{2}|unknown date)", re.I)
_NEGATED = re.compile(r"\b(?:not|never|no)\s+(?=reject|declin)", re.I)
# "has not been rejected", "was not yet rejected": a negation up to two words before the outcome word
_NEGATED_PHRASE = re.compile(r"\b(?:(?:not|never|hasn['\u2019]?t|haven['\u2019]?t|wasn['\u2019]?t|weren['\u2019]?t"
                             r"|isn['\u2019]?t|didn['\u2019]?t)\s+(?:(?:been|yet|ever|formally|officially|actually|really|be)\s+){0,2}"
                             r"|no\s+)(?:reject\w*|denied|declin\w*|turned down)", re.I)
_SENT_WORD_NO = re.compile(r"reject|declin|not (?:moving|selected)|closed|withdrawn", re.I)


def _clean(text):
    """URLs out, runs of white space made one space."""
    return " ".join(_URL.sub(" ", text or "").split())


def machine_note_sent(text):
    """Run / import notes: a Gmail-confirmed 'applied <date>[, <outcome>]' or 'confirmed by Gmail <date>' entry
    (both written by tracker_review.py)."""
    return bool(_SENT_NOTE.search(_clean(text)))


def my_note_rejects(text):
    """The person's own text: any employer-rejection wording, except their own refusals and anything in a URL."""
    text = _NEGATED_PHRASE.sub(" ", _FIRST_PERSON.sub(" ", _clean(text)))
    return is_rejection(text)


def machine_note_rejects(text):
    """Run / import notes: only an explicit recorded outcome. Never bare words like denied or unsuccessful."""
    text = _NEGATED_PHRASE.sub(" ", _clean(text))
    if _RECORDED.search(text):
        return True
    for m in _SENT_NOTE.finditer(text):
        word = _FIRST_PERSON.sub(" ", m.group(1) or "")
        word = "" if _NEGATED.search(word) else word  # "not rejected": no
        if _SENT_WORD_NO.search(word) or is_rejection(word):
            return True
    return "(confirmed by gmail)" in text.lower() and is_rejection(_FIRST_PERSON.sub(" ", text))


def is_rejection(text):
    """True when the text says the firm said no ("Rejected", "not selected", "turned down"). Not "not rejected"."""
    return bool(_REJECTION.search(text or ""))


def block_note(why):
    """The note apply.py writes for a refusal. Neutral words only: it never matches is_rejection, so a note can
    neither block the row itself nor read as a rejection later."""
    kind = "earlier outcome: no offer" if "reject" in (why or "").lower() else "already sent"
    return f"not applied: history check ({kind})"


def overridden(row):
    """URLs of twins the person approved despite (space separated in approved_despite)."""
    return set((row.get("approved_despite") or "").split())


_SENT_CACHE = {}


def _sent_keys(sent_urls):
    """(canonical URLs, requisitions) of every sent URL, computed once per distinct set."""
    key = sent_urls if isinstance(sent_urls, frozenset) else frozenset(sent_urls)
    got = _SENT_CACHE.get(key)
    if got is None:
        if len(_SENT_CACHE) > 8:
            _SENT_CACHE.clear()
        reqs = {dedupe.requisition(u) for u in key}
        got = _SENT_CACHE[key] = ({dedupe.canonical_url(u) for u in key}, {q for q in reqs if q})
    return got


def _known(url, sent_urls):
    if not url or not sent_urls:
        return False
    if url in sent_urls:
        return True
    canon, reqs = _sent_keys(sent_urls)
    if dedupe.canonical_url(url) in canon:
        return True
    req = dedupe.requisition(url)
    return bool(req and req in reqs)


def rejected(row):
    """True when this row alone says the firm said no (outcome or note). Not merely sent."""
    if (row.get("outcome") or "").strip().lower() == "rejected":
        return True
    return my_note_rejects(row.get("my_notes")) or machine_note_rejects(row.get("notes"))


def own_block(row, sent_urls=frozenset()):
    """Why this row alone says "don't apply", or None."""
    if (row.get("outcome") or "").strip().lower() == "rejected":
        return "you were rejected from this job"
    if row.get("status") in SENT:
        return f"this job is already '{row.get('status')}'"
    if _known(row.get("url"), sent_urls):
        return "this job was already sent (status history)"
    if my_note_rejects(row.get("my_notes")):
        return "a note says you were rejected (my_notes)"
    if machine_note_rejects(row.get("notes")):
        return "a note says you were rejected (notes)"
    if machine_note_sent(row.get("notes")):
        return "already sent (confirmed by Gmail)"
    return None


def history_block(row, rows, sent_urls=frozenset()):
    """own_block, or the same job under another row / URL. None = nothing in the way."""
    why = own_block(row, sent_urls)
    if why:
        return why
    for other in dedupe.same_job_rows(rows, row.get("url")):
        if other is row:
            continue
        why = own_block(other, sent_urls)
        if why:
            return f"{why} (other row for the same job: {other.get('url')})"
    return None


def possible_twins(row, rows, sent_urls=frozenset()):
    """Every other row with the same employer and title that says rejected / sent and isn't cleared.
    An approved_despite override clears a twin; possible_duplicate_of clears a twin that is not rejected."""
    firm, title = dedupe.employer(row.get("firm")), dedupe._plain(row.get("title"))
    if not firm or not title:
        return []
    req = dedupe.requisition(row.get("url"))
    despite = overridden(row)
    pdo = (row.get("possible_duplicate_of") or "").strip()
    found = []
    for other in rows:
        if other is row or other.get("url") == row.get("url"):
            continue
        if dedupe.employer(other.get("firm")) != firm or dedupe._plain(other.get("title")) != title:
            continue
        theirs = dedupe.requisition(other.get("url"))
        if req and theirs and req[0] == theirs[0] and req[1] != theirs[1]:
            continue  # one system, two requisition IDs: two jobs
        if other.get("url") in despite:
            continue
        if pdo and other.get("url") == pdo and not rejected(other):
            continue  # same rule as dedupe.already_handled
        if own_block(other, sent_urls):
            found.append(other)
    return found


def possible_history(row, rows, sent_urls=frozenset()):
    """A weak signal: another row with the same employer and title that says rejected / sent. Or None."""
    found = possible_twins(row, rows, sent_urls)
    return found[0] if found else None


def rejected_twin(row, rows, sent_urls=frozenset()):
    """A same-employer, same-title row that says rejected and wasn't cleared by approved_despite. Or None.
    (Ordinary sent / handled twins are dedupe's business, not this.)"""
    return next((t for t in possible_twins(row, rows, sent_urls) if rejected(t)), None)


def twin_refusal(row, rows, sent_urls=frozenset()):
    """The OVERRIDE-style reason text for an unresolved rejected twin, else None. The caller adds its prefix."""
    twin = rejected_twin(row, rows, sent_urls)
    if not twin:
        return None
    return ("may be the same job as " + (twin.get("url") or "") + " (" + (own_block(twin, sent_urls) or "")
            + "); re-approve with override")

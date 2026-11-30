"""Answer order for profiles with  profile_answers_first: true  (off = nothing here changes anything).

  1. Two narrow protections: allowed to work WITHOUT sponsorship -> Yes, and consent to a
     background / drug / credit check -> Yes.
  2. profile.yaml answers.
  3. The remaining built-in defaults.

"Previously applied / interned" and referral questions get no default. Only a profile rule written
about that subject may answer them; otherwise the run pauses. Conviction-history questions are only
ever answered by profile rules. Does not import paths.py.

R1 (always-pause): some subjects never get a built-in or learned answer, whatever profile_answers_first
says: criminal history, disability, salary, relatives at the firm, plus the profile's own never_answer
patterns. Only a profile rule whose own pattern is ABOUT the subject answers them (never_answer: nothing
does). allow_auto switches a built-in category off. With the setting off the rules are a Classic list.
"""
import re

import gpa_cutoff


def enabled(profile):
    value = (profile or {}).get("profile_answers_first")
    if value is None or value is False:
        return False
    if value is True:
        return True
    raise ValueError(f"profile_answers_first in profile.yaml must be true or false, not {value!r}.")


# ---------- the two protections ----------

# Anything about a person's record. "Criminal background CHECK" alone isn't history.
CONVICTION = re.compile(
    r"convict|felon|misdemean|arrest|charged|\bple[ad]d?(ed)?\b|guilty|offen[cs]e|expunge|pending charges|"
    r"\bcrimes?\b|committed|(do|did) you (have|had) .{0,40}(criminal|police) (record|history)|"
    r"have you (ever )?(been|had) .{0,60}(criminal|court)", re.I)

_CHECK = (r"(background (check|investigation|screen(ing)?|verification)|"
          r"criminal (background|history|record)s?( (check|search|screen(ing)?))|"
          r"drug (and alcohol )?(test(ing)?|screen(ing)?)|credit (history )?(check|report|screen(ing)?))")
_CONSENT = (r"\b(willing|consent|agree|authori[sz]e|submit to|undergo|"
            r"(are|will) you (be )?(able|willing|prepared) to (complete|pass|take|undergo))\b")

PROTECTIONS = [
    {"name": "work without sponsorship", "answer": "Yes",
     "match": r"(\b(eligible|authori[sz]ed|able|permitted)\b|\bcan you\b).{0,80}\bwithout\b.{0,60}sponsor",
     # asking whether sponsorship is NEEDED, or the negative form, is left to the profile
     "unless": r"\b(will|do|would|does) you\b.{0,60}\b(require|need)|\bnot (currently )?(eligible|authori[sz]ed|able|permitted)\b|\bunable\b"},
    {"name": "consent to a check", "answer": "Yes",
     "match": rf"{_CONSENT}.{{0,120}}\b{_CHECK}|\b{_CHECK}.{{0,120}}(do you (consent|agree)|are you willing|you consent)",
     "unless": CONVICTION.pattern},
]

# Built-in rules (workday.rules_for) that the protections replace or that must not exist here.
DROPPED_BUILTINS = (
    r"(eligible|authori[sz]ed|able|permitted).{0,60}without.{0,30}sponsor",  # -> protection
    r"background (check|investigation)|drug (test|screen)|credit check",     # -> protection (consent only)
    r"(previously|ever|before) (applied|interned)|interned (with|at) us",    # -> pause
    r"referred by|referral|refer(red)? you",                                 # -> pause
)


# ---------- questions that must be the person's own answer ----------

_APPLIED = re.compile(
    r"\b(previously|ever|before|already|formerly|in the past|prior)\b.{0,80}\b(appl(y|ied)|interned|completed an internship)\b|"
    r"\b(applied|interned)\b.{0,100}\b(before|previously|in the past|in the (last|past) \w+ (months?|years?))\b|"
    r"\b(previous|prior|past) (job )?(applications?\b(?! (process|deadline))|applicant|internships? (with|at))|"
    r"\binterned (with|at|for) (us|our|this)\b|\bhave you applied\b", re.I)
_REFERRAL = re.compile(r"\breferr(ed|als?|ers?|ing)\b(?! to (as|in|above|below|herein))|\brefer(s|red)? you\b", re.I)
_HEARD = re.compile(r"(how|where) did you (first )?(hear|learn|find)", re.I)
_ASKS_WHO = re.compile(r"who referred|referrer|name of .{0,40}referr|were you referred|referred by", re.I)

# Does a profile rule's own pattern talk about the subject? ("preferred name" and "references" don't count.)
_ABOUT = {"applied": re.compile(r"appli(ed|cation)|appl\(|appl(y|ied)|intern(?!al|ation)", re.I),
          "referral": re.compile(r"(?<!p)refer(?!enc)", re.I)}


def guarded(question):
    """The guarded subjects a question asks about: a set of 'applied' and 'referral'."""
    q = " ".join(str(question).split())
    kinds = set()
    if _APPLIED.search(q):
        kinds.add("applied")
    if _REFERRAL.search(q) and not (_HEARD.search(q) and not _ASKS_WHO.search(q)):
        kinds.add("referral")  # "How did you hear about us?" isn't a referral question
    return kinds


# ---------- matching ----------

class ProfileFirst(list):
    """The ordered rules for a profile with the setting on. Each rule has 'source':
    protection, profile or builtin. .never / .allow are the R1 settings (guard() sets them)."""
    never = ()
    allow = frozenset()


class Classic(ProfileFirst):
    """The rules with the setting OFF, plus the R1 always-pause check. A ProfileFirst subclass on purpose:
    workday.answer_for and fill_radios send every ProfileFirst through find / needs_person. No 'source'
    keys, so the dicts stay as they were. .own = ids of the user's own answers: rules."""
    own = frozenset()


def profile_first(rules):
    """True for the profile_answers_first order (applied / referral guarding), not for Classic."""
    return isinstance(rules, ProfileFirst) and not isinstance(rules, Classic)


# ---------- R1: always-pause subjects ----------

DISABILITY = re.compile(r"disabilit|handicap|impairment", re.I)
SALARY = re.compile(
    r"\bsalar(y|ies)\b|\bcompensation\b|\bwages?\b|\bremuneration\b|"
    r"\b(pay|payment) (expectations?|requirements?|range|rate|desired|expected)|"
    r"\b(desired|expected|minimum|target|required|hourly) (hourly |annual |base )?(pay|rate|wage|stipend)\b|"
    r"\bhourly rate\b|\bstipend (expectations?|requirements?)", re.I)
_REL = r"relatives?|family members?|immediate family|spouse|domestic partner|\brelated (to|by)\b|\bin[- ]laws?\b"
_EMP = r"employ|\bwork(s|ing|ed)?\b|\bfirm\b|compan|organi[sz]ation|\bhere\b|\bbank\b|\b(us|our)\b"
RELATIVES = re.compile(rf"({_REL}).{{0,120}}({_EMP})|({_EMP}).{{0,120}}({_REL})", re.I)

ALWAYS = {"criminal": CONVICTION, "disability": DISABILITY, "salary": SALARY, "relatives": RELATIVES}
ORDER = ("criminal", "disability", "salary", "relatives")

# does a profile rule's own pattern talk about the subject?
_ABOUT_ALWAYS = {
    "criminal": re.compile(r"convict|felon|misdemean|arrest|criminal|crime|guilty|offen[cs]e|charge|expunge", re.I),
    "disability": re.compile(r"disabilit|handicap|impair", re.I),
    "salary": re.compile(r"salar|compensation|\bpay|wage|hourly|remunerat|stipend", re.I),
    "relatives": re.compile(r"relative|family|spouse|partner|related|in-?law", re.I),
}

REASONS = {"applied": "previously applied / referral", "criminal": "criminal history", "disability": "disability",
           "salary": "salary", "relatives": "relatives at the firm", "never_answer": "on your never-answer list",
           "placeholder": "saved answer needs a job detail this job lacks"}


def guard_settings(profile):
    """(never: list of compiled patterns, allow: set of category names). ValueError on bad input."""
    profile = profile or {}
    never_raw = profile.get("never_answer")
    if never_raw is None:
        never_raw = []
    if not isinstance(never_raw, list):
        raise ValueError("never_answer in profile.yaml must be a list of patterns.")
    never = []
    for item in never_raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"never_answer in profile.yaml: each item must be a non-empty pattern, not {item!r}.")
        try:
            never.append(re.compile(item, re.I))
        except re.error as e:
            raise ValueError(f"never_answer in profile.yaml: {item!r} is not a valid pattern ({e}).")
    allow_raw = profile.get("allow_auto")
    if allow_raw is None:
        allow_raw = []
    if not isinstance(allow_raw, list):
        raise ValueError("allow_auto in profile.yaml must be a list of category names.")
    unknown = [a for a in allow_raw if a not in ALWAYS]
    if unknown:
        raise ValueError(f"allow_auto in profile.yaml: unknown name {unknown[0]!r}. Use: " + ", ".join(ALWAYS) + ".")
    return never, set(allow_raw)


class Settings(list):
    """Only the R1 settings, for code that has no rules object (text_answers boxes, the learn pool)."""

    def __init__(self, profile=None):
        super().__init__()
        self.never, self.allow = guard_settings(profile)


def settings(profile):
    return Settings(profile)


def pause_kind(question, rules=None):
    """'never_answer', or the first built-in category the question is about (criminal, disability,
    salary, relatives) that is not switched off, else None. rules carries .never / .allow if it has them."""
    q = " ".join(str(question).split())
    for pat in getattr(rules, "never", None) or ():
        if pat.search(q):
            return "never_answer"
    allow = getattr(rules, "allow", None) or ()
    for kind in ORDER:
        if kind not in allow and ALWAYS[kind].search(q):
            return kind
    return None


def _about(rule, kind, kinds=()):
    m = str(rule["match"])
    return bool(_ABOUT_ALWAYS[kind].search(m)) and all(_ABOUT[k].search(m) for k in kinds)


def own_answer(question, user_rules, kind):
    """The answer of the first user rule that hits the question and is about the subject, else None.
    kind 'never_answer': nothing answers."""
    if kind is None or kind == "never_answer":
        return None
    for r in user_rules or ():
        if _hit(r["match"], question) and _about(r, kind):
            return str(r["answer"])
    return None


def guard(rules, profile):
    """The finished rules for a run: a ProfileFirst (setting on) or a Classic (off), same dicts, with the
    R1 settings. Called last by generic.rules_for."""
    never, allow = guard_settings(profile)
    if enabled(profile):
        out = ProfileFirst(list(rules))
    else:
        out = Classic(list(rules))
        out.own = frozenset(id(r) for r in (profile.get("answers") or []))
    out.never, out.allow = never, allow
    return gpa_cutoff.attach(out, profile)


def build(builtins, profile_rules):
    return ProfileFirst(
        [{**r, "source": "protection"} for r in PROTECTIONS]
        + [{**r, "source": "profile"} for r in profile_rules]
        + [{**r, "source": "builtin"} for r in builtins if r["match"] not in DROPPED_BUILTINS])


def _hit(pattern, text):
    return re.search(pattern, text, re.I | re.M)


def find(question, rules):
    """The rule that answers this question, or None. ProfileFirst: the profile-first order. Classic: the
    plain first match, except for the always-pause subjects. A Yes/No GPA cutoff question is answered
    from the GPA before any rule."""
    if not pause_kind(question, rules):
        cut = gpa_cutoff.rule(question, rules)
        if cut:
            return cut
    if isinstance(rules, Classic):
        kind = pause_kind(question, rules)
        if kind == "never_answer":
            return None
        if kind:
            return next((r for r in rules if id(r) in rules.own and _hit(r["match"], question)
                         and _about(r, kind)), None)
        return next((r for r in rules if _hit(r["match"], question)), None)
    joined = " ".join(str(question).split())  # the protections read a wrapped question as one line
    for r in rules:
        if r["source"] == "protection" and _hit(r["match"], joined) and not _hit(r["unless"], joined):
            return r
    kinds = guarded(question)
    own = [r for r in rules if r["source"] == "profile"]
    kind = pause_kind(question, rules)
    if kind == "never_answer":
        return None
    if kind:
        return next((r for r in own if _hit(r["match"], question) and _about(r, kind, kinds)), None)
    if kinds:
        return next((r for r in own if _hit(r["match"], question)
                     and all(_ABOUT[k].search(r["match"]) for k in kinds)), None)
    return next((r for r in rules if r["source"] != "protection" and _hit(r["match"], question)), None)


def needs_person(question, rules):
    """True when the run has to pause: no rule may answer a guarded or always-pause question."""
    if not isinstance(rules, ProfileFirst):
        return False
    kind = pause_kind(question, rules)
    if not kind and not isinstance(rules, Classic) and guarded(question):
        kind = "applied"
    if kind and find(question, rules) is None:
        _KINDS[" ".join(str(question).split())] = kind
        return True
    return False


# ---------- pausing ----------

HELD, ASKED = [], set()
_KINDS = {}  # question -> why it needs the person (set by needs_person)
_WHY = {}    # held question -> kind  # waiting to be shown / (step, question) already shown, for the current application


def reset():
    HELD.clear()
    ASKED.clear()
    _KINDS.clear()
    _WHY.clear()


def hold(question, kind=None):
    q = " ".join(str(question).split())
    if q not in HELD:
        HELD.append(q)
    _WHY[q] = kind or _KINDS.get(q) or pause_kind(q) or "applied"


def ask_held(page, pause, step):
    """One pause listing every held question not shown yet on this step, even if the form marks it
    optional. step() names the step, so the same wording on a later step is asked again."""
    if not HELD:
        return []
    here = step()
    new = [q for q in HELD if (here, q) not in ASKED]
    why = {q: REASONS.get(_WHY.get(q), REASONS["applied"]) for q in new}
    HELD.clear()
    if not new:
        return []
    ASKED.update((here, q) for q in new)
    pause(page, "These questions need your own answer:\n"
          + "".join(f"      - {q[:160]} ({why[q]})\n" for q in new)
          + "    Answer them in the browser, DON'T click Next or Submit, the script will go on.")
    return new

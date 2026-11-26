"""Answer order for profiles with  profile_answers_first: true  (off = nothing here changes anything).

  1. Two narrow protections: allowed to work WITHOUT sponsorship -> Yes, and consent to a
     background / drug / credit check -> Yes.
  2. profile.yaml answers.
  3. The remaining built-in defaults.

"Previously applied / interned" and referral questions get no default. Only a profile rule written
about that subject may answer them; otherwise the run pauses. Conviction-history questions are only
ever answered by profile rules. Does not import paths.py.
"""
import re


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
    protection, profile or builtin."""


def build(builtins, profile_rules):
    return ProfileFirst(
        [{**r, "source": "protection"} for r in PROTECTIONS]
        + [{**r, "source": "profile"} for r in profile_rules]
        + [{**r, "source": "builtin"} for r in builtins if r["match"] not in DROPPED_BUILTINS])


def _hit(pattern, text):
    return re.search(pattern, text, re.I | re.M)


def find(question, rules):
    """The rule that answers this question under the profile-first order, or None."""
    joined = " ".join(str(question).split())  # the protections read a wrapped question as one line
    for r in rules:
        if r["source"] == "protection" and _hit(r["match"], joined) and not _hit(r["unless"], joined):
            return r
    kinds = guarded(question)
    own = [r for r in rules if r["source"] == "profile"]
    if kinds:
        return next((r for r in own if _hit(r["match"], question)
                     and all(_ABOUT[k].search(r["match"]) for k in kinds)), None)
    if CONVICTION.search(joined):
        return next((r for r in own if _hit(r["match"], question)), None)
    return next((r for r in rules if r["source"] != "protection" and _hit(r["match"], question)), None)


def needs_person(question, rules):
    """True when the run has to pause: setting on, guarded question, no profile rule for it."""
    return isinstance(rules, ProfileFirst) and bool(guarded(question)) and find(question, rules) is None


# ---------- pausing ----------

HELD, ASKED = [], set()  # waiting to be shown / (step, question) already shown, for the current application


def reset():
    HELD.clear()
    ASKED.clear()


def hold(question):
    q = " ".join(str(question).split())
    if q not in HELD:
        HELD.append(q)


def ask_held(page, pause, step):
    """One pause listing every held question not shown yet on this step, even if the form marks it
    optional. step() names the step, so the same wording on a later step is asked again."""
    if not HELD:
        return []
    here = step()
    new = [q for q in HELD if (here, q) not in ASKED]
    HELD.clear()
    if not new:
        return []
    ASKED.update((here, q) for q in new)
    pause(page, "These questions need your own answer (previously applied / referral):\n"
          + "".join(f"      - {q[:160]}\n" for q in new)
          + "    Answer them in the browser, DON'T click Next or Submit, the script will go on.")
    return new

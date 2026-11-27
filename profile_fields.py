"""Optional profile fields (T5): middle name, pronouns, class year, minor, honors, coursework,
SAT/ACT, skills, preferred locations, start date, citizenship status.

Every key is blank in profile.example.yaml. A blank key is never used, so a profile that doesn't
fill these in behaves exactly as before. generic.py and the Workday flow both add these on top of
workday.rules_for(), which stays unchanged. Does not import paths.py.
"""
import re

KEYS = ("middle_name", "pronouns", "class_year", "minor", "honors", "coursework", "sat_score",
        "act_score", "skills", "locations_ranked", "available_from", "citizenship_status")

# Text boxes: (label pattern, key). Checked after generic.TEXT_FIELDS, so "First name" etc. win.
TEXT_FIELDS = [
    (r"middle (name|initial)", "middle_name"),
    (r"pronoun", "pronouns"),
    (r"^\W*minor( field of study| area of study)?\W*$", "minor"),  # never "Are you a minor?"
    (r"honou?rs|awards", "honors"),
    (r"course ?work|courses (taken|completed)", "coursework"),
    (r"\bSAT\b", "sat_score"),
    (r"\bACT\b.{0,15}(?i:score|composite)|^\W*ACT\W*$", "act_score"),
    (r"^\W*((relevant|technical|key|additional) )?skills\W*$", "skills"),
    (r"(preferred|desired) (office |work )?locations?|location preferences?", "locations_ranked"),
    # not a bare "Start date": that's a job on the resume (fill_missing_start_dates)
    (r"(available|desired|preferred|internship|earliest( possible)?) start date|date available|available (to )?start|when (can|could) you start", "available_from"),
    (r"^(?!.*country).*citizenship( status)?\W*$|citizenship status", "citizenship_status"),  # not "Country of citizenship"
]
CASE_SENSITIVE = {"sat_score", "act_score"}  # "SAT"/"ACT" in capitals only, not "act" in "Fair Credit Reporting Act"
SHORT_ONLY = {"minor", "skills"}             # a short label, not a question that mentions skills


def value(profile, key):
    """The profile value as text: lists joined with '; ' (in order, for ranked locations)."""
    v = (profile or {}).get(key)
    if isinstance(v, (list, tuple)):
        v = "; ".join(str(x).strip() for x in v if str(x).strip())
    return str(v).strip() if v not in (None, "") else ""


def first(profile, key):
    """For dropdowns: the first entry of a list (top-ranked location), or the value itself."""
    v = (profile or {}).get(key)
    if isinstance(v, (list, tuple)):
        v = next((x for x in v if str(x).strip()), "")
    return str(v).strip() if v not in (None, "") else ""


def text_field(label, profile):
    """(value, key) for a text box with this label, or (None, None)."""
    label = label or ""
    for pat, key in TEXT_FIELDS:
        flags = 0 if key in CASE_SENSITIVE else re.I
        if not re.search(pat, label, flags):
            continue
        if key in SHORT_ONLY and ("?" in label or len(" ".join(label.split())) > 40):
            continue
        v = value(profile, key)
        if v:
            return v, key
    return None, None


ALTERNATES = {}  # T17: top-ranked location -> the next ones, tried by generic.pick_option when it isn't listed


def ranked(profile, key):
    v = (profile or {}).get(key)
    vals = v if isinstance(v, (list, tuple)) else [v]
    return [str(x).strip() for x in vals if x not in (None, "") and str(x).strip()]


def rules(profile):
    """Dropdown / radio answer rules, in the same shape as workday.rules_for(). Blank keys add nothing."""
    p = profile or {}
    locs = ranked(p, "locations_ranked")
    ALTERNATES.clear()
    for i, loc in enumerate(locs):
        ALTERNATES[loc.casefold()] = locs[i + 1:]
    out = [
        {"match": r"class (year|standing)|year in (school|college)|academic (year|standing|level)|current (year|class) (in|at)|student (status|standing|classification)",
         "answer": first(p, "class_year")},
        {"match": r"citizenship status|status of (your )?citizenship|citizenship.{0,20}(immigration|residency) status|^\s*citizenship\s*\*?\s*$",
         "answer": first(p, "citizenship_status")},
        {"match": r"pronoun", "answer": first(p, "pronouns")},
        {"match": r"^\s*minor\s*\*?\s*$", "answer": first(p, "minor")},
        {"match": r"(second|2nd) (choice|preference).{0,20}location|location.{0,10}(choice|preference)?\s*(#\s*)?2\b",
         "answer": locs[1] if len(locs) > 1 else ""},
        {"match": r"(third|3rd) (choice|preference).{0,20}location|location.{0,10}(choice|preference)?\s*(#\s*)?3\b",
         "answer": locs[2] if len(locs) > 2 else ""},
        {"match": r"(preferred|desired|first choice).{0,20}(office |work )?location|location preference|location.{0,10}(choice|preference)?\s*(#\s*)?1\b",
         "answer": first(p, "locations_ranked")},
    ]
    return [r for r in out if r["answer"]]


def add_rules(base, profile):
    """workday.rules_for(profile) plus these rules, kept last so built-ins and profile rules win."""
    extra = rules(profile)
    if not extra:
        return base
    try:
        import answers
        if isinstance(base, answers.ProfileFirst):
            return answers.ProfileFirst(list(base) + [{**r, "source": "builtin"} for r in extra])
    except ImportError:
        pass
    return list(base) + extra

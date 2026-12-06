"""Is this person eligible? Separate from whether the role is relevant (classify.py) and from
approval (approval.py): "eligible" here never lets anything be applied to.

    assess(title, description, settings) -> {"job_kind", "eligibility", "eligibility_reason"}

eligibility is "ineligible" only when the posting says something that rules the person out, "eligible"
only when it says something that includes them, and "review" for everything else, including a missing
description. These are text patterns: they can misread a posting.

settings (firms.yaml, search: eligibility:)
    graduation: "2028-05"          month the person graduates
    internship_years: [2027]       internship years before the final spring
    fulltime_start_from: "2028-06"
All three come from the person's own settings; nothing here assumes a graduation year or class.

How postings are read: the text is cut into sentences (also where bullet breaks were lost and words run
together, "reportingSelf-starter"). Graduation dates are read per sentence: "May/June 2028" covers both
months ("Dec/May 2028" starts the December of the year before), and dates joined by "-", "to", "through", "until" or "between X and Y" form one span while other
dates stay single. A maximum of experience ("fewer than two years") is not a bar. Class standing is
worked out from the graduation month and the program year ("Rising Juniors Only" excludes a person who
is a rising senior that summer). Return / conversion programs are never "eligible". Every "ineligible"
reason that quotes the posting quotes the text around the words that matched, and a result whose quote
doesn't contain those words is downgraded to "review" ("check by hand: ...").
"""
import re

KINDS = ("internship", "off_cycle", "part_time", "full_time", "rotational", "fellowship",
         "early_career", "unknown")

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
SEASONS = {"winter": (1, 3), "spring": (1, 6), "summer": (5, 8), "fall": (8, 12), "autumn": (8, 12)}
_MONTH = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?")
# "May 2028", "Spring 2028", "2028", and month pairs sharing one year: "May/June 2028", "May-June 2028",
# "May or June 2028" (word2 is the second month)
_WHEN = re.compile(rf"\b(?:(?P<word>{_MONTH}|winter|spring|summer|fall|autumn)"
                   rf"(?:\s*(?P<sep>/|-|–|—|\bor\b|\band\b|\bto\b|\bthrough\b|\bthru\b|\buntil\b)\s*(?P<word2>{_MONTH})\b)?"
                   rf"\b\.?,?\s*(?:of\s+)?)?"
                   rf"(?P<year>20[2-3]\d)\b", re.I)


def _is_alt(m):
    """Is "May or August 2028" / "May/June 2028" a list of separate months (not a range)?"""
    sep = (m["sep"] or "").lower()
    if not m["word2"] or sep not in ("/", "or", "and"):
        return False
    return not (sep == "and" and re.search(r"\bbetween\s+$", m.string[:m.start()], re.I))


def _alternatives(m):
    """The separate month spans of "May or August 2028" / "May/June 2028", else None (a range or one month)."""
    if not _is_alt(m):
        return None
    year, w1, w2 = int(m["year"]), m["word"].lower(), m["word2"].lower()
    first = SEASONS[w1] if w1 in SEASONS else (MONTHS[w1[:3]],) * 2
    c = MONTHS[w2[:3]]
    return [(_index(year, first[0]), _index(year, first[1])), (_index(year, c), _index(year, c))]


def _index(year, month):
    return year * 12 + month - 1


def _span(word, year, word2=None, sep=None):
    """(first month, last month) covered by 'May 2028', 'Spring 2028', 'May/June 2028' or just '2028'."""
    year, word = int(year), (word or "").lower()
    if not word:
        return _index(year, 1), _index(year, 12)
    if word in SEASONS:
        a, b = SEASONS[word]
    else:
        a = b = MONTHS[word[:3]]
    if word2:  # "May-June 2028": same year, span covers both months
        c = MONTHS[word2.lower()[:3]]
        if word not in SEASONS and a > c and sep in ("-", "–", "—"):  # "Dec - May 2028": real range  # "Dec/May 2028": the first month is the year before
            return _index(year - 1, a), _index(year, c)
        a, b = min(a, c), max(b, c)  # (alternatives are listed separately by _alternatives)
    return _index(year, a), _index(year, b)


def _sentences(text):
    text = re.sub(rf"\b({_MONTH})\.", r"\1", text or "", flags=re.I)  # "Dec. 2027" is not two sentences
    # Descriptions pasted without their bullet breaks run words together: "reportingSelf-starter",
    # "functions.EducationBachelor". Split only after sentence-ending marks, never inside a CamelCase word
    # ("FactSet", "PowerPoint", "McKinsey" stay whole).
    text = re.sub(rf"(?<=[.:;)])(?=(?!(?i:{_MONTH}|fall|spring|summer|winter|autumn|class)\b)[A-Z][a-z]{{2,}})", "\n", text)
    # a heading run into its body ("Expected graduation:Candidates must ...") stays with it
    text = re.sub(r"(?i)((?:graduation|grad date|class year|eligibility|requirements?)\s*:)\n", r"\1 ", text)  # "graduation:December 2028" stays
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+|[\n\r•·●▪]+", text) if s.strip()]


# ---------- graduation window ----------

# Wording that introduces graduation dates. A job NAMED "Undergraduate Intern", "Graduate Internship"
# or "Graduate Analyst" is not such wording.
_GRAD = re.compile(
    rf"\bgraduat(ion\b|ing\b|ed\b|es? (in|on|by|between|from|before|after|no|of|with|within)\b)|"
    rf"\bgraduate (?=({_MONTH}|winter|spring|summer|fall|autumn)?\.? ?20\d\d\b(?! (intern|analyst|program)))|"
    rf"(?:\b(?:{_MONTH}|winter|spring|summer|fall|autumn)\.? )?\b20\d\d graduates\b|\bclass(es)? of\b|"
    rf"degree (completion|conferr)|complet\w+ (your |a |their )?(bachelor|undergraduate|degree)", re.I)

_SEASON = r"(?:winter|spring|summer|fall|autumn)"
_ROLE = r"(?:intern(?:ship)?s?|analyst|associate|program(?:me)?|co-?op)"
# dates that name the job ("Summer 2028 internship", "internship in summer 2027"), not a graduation
_PROGRAM_DATES = re.compile(
    rf"\b(?:{_SEASON} (?:of )?20\d\d|20\d\d {_SEASON})(?=\W+(?:[\w&'-]+\W+){{0,4}}?{_ROLE}\b)|"
    rf"(?<=\b20\d\d )\b{_ROLE}\b(?!x)x|"
    rf"\b20\d\d(?= (?:[\w&'-]+ ){{0,3}}?{_SEASON} {_ROLE})|"
    rf"(?:(?<=intern )|(?<=internship )|(?<=program )|(?<=analyst ))(?:in|for|during) (?:the )?"
    rf"(?:{_SEASON} )?(?:of )?20\d\d", re.I)


def _without_program_dates(sentence):
    def drop(m):
        # "graduating in Spring 2028 program applicants": that date IS the graduation date
        if re.search(r"(graduat\w*|class of)\W+(?:\w+\W+){0,3}$", sentence[:m.start()], re.I):
            return m[0]
        return " "
    return _PROGRAM_DATES.sub(drop, sentence)


def _clauses(s):
    """Parts of one sentence that stand on their own: split on ";", ", and", ", but" and "eligible,"."""
    return [c for c in re.split(r";|,\s*(?:and|but)\s+|(?<=eligible),", s, flags=re.I) if c.strip()]


def _clause_of(s, pos):
    at = 0
    for c in re.split(r"(;|,\s*(?:and|but)\s+|(?<=eligible),)", s, flags=re.I):
        if pos < at + len(c):
            return c
        at += len(c)
    return s


def graduation_verdicts(text, grad, mine=None, rescued=None):
    """For every sentence that states graduation dates: True if it includes `grad`, else False.
    `mine` (years before graduating that summer): a sentence that also names that class standing
    ("or rising senior") doesn't rule the person out; such a sentence is appended to `rescued`."""
    out = []
    for s in _sentences(text):
        # dates are read from the whole sentence; a preference only cancels it when it is in a clause with dates
        # a date preference rules nobody out, unless the same sentence also states a hard requirement
        pref = bool(_DATE_PREFERRED.search(s)) and not _HARD.search(s) and len(_WHEN.findall(s)) == 1
        if not _GRAD.search(s) or pref:  # a preference rules nobody out
            continue
        s = _without_program_dates(s)
        found = list(_WHEN.finditer(s))
        if not found:
            continue
        n_before = len(out)
        spans = [_span(m["word"], m["year"], m["word2"], "-" if m["word2"] and not _is_alt(m) else None) for m in found]
        after = s[found[-1].end():]
        before = s[:found[0].start()]
        if re.match(r"\s*(or|and) (later|after|beyond|thereafter)", after, re.I) or \
                re.search(r"(no (earlier|sooner) than|on or after|graduat\w* after)\s*$", before, re.I):
            low = spans[0][0]
            if re.search(r"graduat\w* after\s*$", before, re.I):
                low = spans[0][1] + 1
            out.append(grad >= low)
        elif re.match(r"\s*(or|and) (earlier|before|prior)", after, re.I) or \
                re.search(r"(no later than|on or before|graduat\w* (by|before))\s*$", before, re.I):
            out.append(grad <= spans[-1][1])
        elif len(found) >= 2 and any(_is_range(s, found, i) for i in range(1, len(found))):
            # dates joined as a range form one span; the other dates in the sentence stay single
            def parts(i):
                return [[a] for a in (_alternatives(found[i]) or [])] or [[spans[i]]]
            groups = parts(0)
            for i in range(1, len(found)):
                if _is_range(s, found, i):
                    groups[-1].append(spans[i])
                else:
                    groups.extend(parts(i))
            out.append(any(min(a for a, _ in g) <= grad <= max(b for _, b in g) for g in groups))
        else:  # a list of allowed dates: "2029 or 2030", "Class of 2028"
            flat = []
            for m, sp in zip(found, spans):
                flat.extend(_alternatives(m) or [sp])
            out.append(any(a <= grad <= b for a, b in flat))
        if mine is not None and len(out) > n_before and not out[-1] and \
                _standing_alternative(s, mine):  # "... or rising senior": an alternative, not "and"
            out[-1] = True
            if rescued is not None:
                rescued.append(s)
    return out


# the standing is offered as an alternative to the dates ("Class of 2026 or 2027 or rising senior"), not as a
# second requirement ("rising seniors graduating between December 2027 and March 2028")
_ANY_NEGATION = re.compile(r"\b(?:not|no|never|except|excluding|excludes?|excluded|ineligible|closed\s+to|cannot|can['\u2019]t)\b"
                           r"|n['\u2019]t\b", re.I)
_STD = r"(?:rising|current|incoming)\s+(?:freshm[ae]n|sophomores?|juniors?|seniors?)"
_STANDING_OR = re.compile(r"\d{4}\)?\s*,?\s+or\s+(?:an?\s+|the\s+)?(" + _STD + r")\b"
                          r"|\b(" + _STD + r")\s+or\s+(?:the\s+)?(?:class\s+of\s+)?\d{4}", re.I)


def _standing_alternative(s, mine):
    """The person's own standing is offered as an alternative to a year, in that same phrase."""
    if _ANY_NEGATION.search(s):  # "not open to ... or rising seniors": no rescue, judged on the dates as before
        return False
    return any(_mine_named(m.group(1) or m.group(2), mine, invite=False) for m in _STANDING_OR.finditer(s))


def _is_range(sentence, found, i=1):
    """Are dates i-1 and i of the sentence the two ends of one range?"""
    gap = sentence[found[i - 1].end():found[i].start()]
    if re.fullmatch(r"\s*(-|–|—|to|through|thru|until)\s*", gap, re.I):
        return True
    start = found[i - 2].end() if i > 1 else 0  # a "between" must come after the previous date
    return bool(re.fullmatch(r"\s*and\s*", gap, re.I)
                and re.search(r"\bbetween\b", sentence[start:found[i - 1].start()], re.I))


# ---------- what kind of job ----------

_INTERN_WORD = re.compile(r"\bintern(ship)?s?\b|\bco-?op\b", re.I)
_FULL_TIME = re.compile(r"full[- ]time|new[- ]grad|graduate (analyst|program|scheme)|entry[- ]level", re.I)
# "Summer Analyst" / "Summer 2027 Investment Banking Analyst": the industry's names for internships
_SUMMER_JOB = re.compile(r"\bsummer\b\W+(?:[\w&'/]+\W+){0,5}?(analyst|associate|scholar)\b|\bsummer (program|scholar)", re.I)
# weaker: "Analyst, Summer 2027"
_ROLE_THEN_SUMMER = re.compile(r"\b(analyst|associate)\b(?! program| development)\W{1,4}summer\b", re.I)


def job_kind(title, desc=""):
    """When it could be full-time, the answer is "full_time" or "unknown": both are applied to by hand."""
    t, head = title or "", (desc or "")[:3000]
    if re.search(r"fellow(ship)?s?\b", t, re.I):
        return "fellowship"
    if re.search(r"insight (day|week|program|series)|early insight|mentorship|accelerator|immersion|"
                 r"discovery (day|program)|pre-?internship|spring week|workshop", t, re.I):
        return "early_career"
    intern = bool(_INTERN_WORD.search(t))
    summer_job = bool(_SUMMER_JOB.search(t)) and not re.search(r"\bstart(s|ing)?\b", t, re.I)
    rotation = re.search(r"rotation(al)?\b|(leadership )?development program|\bF[LR]DP\b|\bFRP\b", t, re.I)
    if not intern and _FULL_TIME.search(t):  # says full-time: "summer" is then a start date
        return "rotational" if rotation else "full_time"
    student = intern or summer_job
    if re.search(r"off-?cycle", t, re.I) or (student and re.search(r"\b(spring|fall|winter|autumn)\b", t, re.I)):
        return "off_cycle"
    if re.search(r"part[- ]time", t, re.I):
        return "part_time"
    if student:
        return "internship"
    if rotation:
        return "rotational"
    if re.search(r"analyst program|analyst development", t, re.I):
        return "full_time"
    says_intern = re.search(r"\b(this|our|the) ([\w-]+ ){0,4}internship\b|\binternship program\b|"
                            r"\bas an? ([\w-]+ ){0,3}intern\b", head, re.I)
    says_full = re.search(r"\b(this is a|is an?) full[- ]time\b|full[- ]time (position|role|analyst|program)\b|"
                          r"new graduates?\b", head, re.I)
    if _ROLE_THEN_SUMMER.search(t):
        return "unknown" if says_full and not says_intern else "internship"
    if says_intern:
        return "internship"
    if says_full:
        return "full_time"
    return "unknown"


def program_start(title, desc=""):
    """(season or '', year) the posting is for, from the title first, else the description."""
    for text in (title, (desc or "")[:3000]):
        hits = []
        for m in re.finditer(r"\b(?:(winter|spring|summer|fall|autumn)\s+(?:of\s+)?(20[2-3]\d)|"
                             r"(20[2-3]\d)\s+(?:[\w&,'-]+\s+){0,6}?(winter|spring|summer|fall|autumn))\b", text, re.I):
            season, year = (m[1], m[2]) if m[1] else (m[4], m[3])
            if not _GRAD.search(text[max(0, m.start() - 70):m.start()]):  # not "graduating in Spring 2028"
                hits.append((season.lower().replace("autumn", "fall"), int(year)))
        if hits:
            return hits[0]
        if text == title:
            m = re.search(r"\b(20[2-3]\d)\b", title)
            if m and not re.search(r"class of\s*$", title[:m.start()], re.I):
                return "", int(m[1])
    return "", None


# ---------- things that rule a person out ----------

def _quote(s, m):
    return _quote_span(s, m.start(), m.end())


def _quote_span(s, start, end):
    """About 60 characters before and 80 after the match (always the whole match), cut at word edges,
    with "..." where the sentence goes on."""
    left, right = max(0, start - 60), min(len(s), end + 80)
    if left > 0 and not s[left - 1].isspace():
        nxt = re.search(r"\s", s[left:start])
        left = left + nxt.end() if nxt else start
    if right < len(s) and not s[right].isspace():
        prev = [x.start() for x in re.finditer(r"\s", s[end:right])]
        right = end + prev[-1] if prev else end
    return ("..." if left > 0 else "") + s[left:right].strip() + ("..." if right < len(s) else "")


def _norm(text):
    return " ".join((text or "").lower().split())


def _guard(status, reason, matched):
    """An "ineligible" reason that quotes the posting must quote the words that matched; if it doesn't,
    the rule misfired and a person has to look."""
    if status == "ineligible" and matched and reason.count('"') >= 2:
        quoted = reason[reason.index('"') + 1:reason.rindex('"')]
        if _norm(matched) not in _norm(quoted):
            return "review", "check by hand: " + reason
    return status, reason


def _undergrads_welcome(text):
    return bool(re.search(r"bachelor|undergraduate|\bB\.?[AS]\.?\b(?=.{0,20}(degree|candidate|student))", text, re.I))


# A word for an undergraduate degree or student, and for a higher one it can be listed beside
_UG = r"(?:bachelor(?:['’]s|s['’]?)?|under-?graduates?(?: degree)?|\bB\.?[AS](?:c)?\b\.?)"
_HIGHER = r"(?:master(?:['’]s|s['’]?)?|M\.?[AS](?:c)?\b|MBA|Ph\.?\s?D|graduate|doctora\w+|JD\b)"
_JOIN = r"(?:\s+degree)?\s*(?:,|/|\bor\b|\band/or\b|\band\b)\s*(?:an?\s+)?(?:[\w-]+\s+)?"
_UG_OFFERED = [re.compile(rx, re.I) for rx in (
    rf"{_UG}{_JOIN}{_HIGHER}",                                   # Bachelor's, Master's or PhD
    rf"{_HIGHER}(?:\s+(?:degree|students?|candidates?))?{_JOIN}{_UG}",
    rf"\b(?:pursuing|enrolled in|working towards?|completing|studying for|candidates? for)\s+"
    rf"(?:(?:an?|the|your|accredited|full[- ]time|four[- ]year|4[- ]year)\s+){{0,3}}{_UG}",
    rf"(?:under-?graduates\b|{_UG}\s+(?:students?|candidates?|juniors|seniors))[^.]{{0,60}}"
    rf"\b(?:eligible|welcome|may apply|can apply|encouraged to apply|invited to apply)",
    rf"{_UG}\s+(?:students?|candidates?)\s+(?:who are\s+)?(?:pursuing|studying|majoring|enrolled|graduating)",
    r"\b(?:open to|we welcome|accepting|seeking|looking for|hiring|designed for|intended for)\s+"
    rf"(?:[\w-]+\s+){{0,3}}{_UG}",
    r"\b(?:rising|current) (?:juniors?|seniors?)\b")]
_UG_REFUSED = re.compile(r"\bnot (?:be )?(?:eligible|open|accept\w*|considered)|\bno under-?grad", re.I)


def _undergrads_offered(desc):
    """Does a sentence offer the job to undergraduates? A bachelor's that is only mentioned (a colleague's,
    or one you must already hold) isn't an offer."""
    return any(rx.search(s) for s in _sentences(desc) if not _UG_REFUSED.search(s) for rx in _UG_OFFERED)


# Wording that makes a PhD a requirement of the applicant, not just a word near "students" or "required"
_PHD = r"Ph\.?\s?D\b\.?"
_PHD_REQUIRED = re.compile(
    rf"\b(?:enrolled in|pursuing|working towards?|completing|candidate for)\s+(?:[\w'’-]+\s+){{0,4}}{_PHD}|"
    rf"\bmust (?:be|have|hold)\s+(?:an?\s+)?(?:[\w'’-]+\s+){{0,2}}{_PHD}|"
    rf"{_PHD}(?:\s+degree)?\s+(?:is\s+)?required|{_PHD}\s+(?:students?|candidates?)\s+only|"
    rf"\b(?:only|open(?: only)? to)\s+(?:current\s+)?{_PHD}", re.I)
_ABOUT_OTHERS = re.compile(r"\b(?:support\w*|sponsor\w*|reimburs\w*|tuition|our team|colleagues?|mentor\w*|alumni)\b",
                           re.I)


# "Master's students are also eligible", "Eligible master's students must...": the degree is welcome, not required
# the degree is offered, not demanded: "eligible master's students ...", "PhD students are also welcome".
# A bare "eligible" is not enough ("To be eligible, you need to be pursuing a master's").
_OFFERED_TO = re.compile(r"\beligible\s+(?:\w+\s+)?(?:master|graduate|mba|ph\.?d|doctoral)"
                         r"|\balso\s+(?:welcome|eligible|considered|encouraged|accept)\w*|\bare\s+(?:also\s+)?welcome\b"
                         r"|\b(?:master['\u2019]?s|graduate|mba|ph\.?d|doctoral)\s+(?:\w+\s+)?students\s+(?:may|can)\s+(?:also\s+)?apply\b"
                         r"(?!\s+(?:only|if|provided))", re.I)
_PREFERENCE = re.compile(r"\b(?:preferred|ideally|a plus|nice to have)\b", re.I)
# a preference about the graduation date itself: "May 2028 graduates preferred", "ideally graduating in 2028",
# "preferred graduation date: May 2028" (not "a preferred major")
# "Eligible master's students must have fewer than two years ..." stays an invitation; "must be enrolled in" doesn't
_DEGREE_HARD = re.compile(r"\b(?:only|required|requires|must be|must hold|must (?:have|possess) (?:a|an)\b"
                          r"|need to be|needs to be|to be eligible|if|provided|unless|when)\b", re.I)
_HARD = re.compile(r"\b(?:must|required|requires|need to|needs to|only)\b", re.I)
_DATE_PREFERRED = re.compile(
    r"\b(?:ideally|preferably)\b[^.;]{0,40}\b(?:graduat\w*|class of|\d{4})"
    r"|\b\d{4}\)?\s+(?:graduat\w*|grads?|candidates?|students?|applicants?)?\s*(?:are\s+|is\s+)?(?:strongly\s+)?"
    r"(?:preferred|a plus|nice to have)\b"
    r"|\bpreferred\s+(?:graduation|grad)\s+(?:date|year|month)", re.I)


def _degree_bar(title, desc):
    """(reason, matched words) or None."""
    if re.search(r"\bMBA\b", title) and not re.search(r"under ?grad|bachelor|non-?MBA", title, re.I):
        return "the title says MBA", None
    if re.search(r"\bPh\.?D\b", title, re.I):
        return "the title says PhD", None
    mentioned = _undergrads_welcome(desc)
    need = r"(currently )?(enrolled|pursuing|candidates?|students?|required|must (have|hold|be))"
    for degree, name in ((r"\bMBA\b", "an MBA"), (r"\bPh\.?D\b", "a PhD"), (r"\bmaster'?s\b", "a master's degree")):
        phd = name == "a PhD"
        # For MBA and master's, any undergraduate mention cancels the bar. For a PhD only an offer to
        # undergraduates does, however it's worded ("BS, MS or PhD").
        if _undergrads_offered(desc) if phd else mentioned:
            continue
        for s in _sentences(desc):
            if mentioned:
                asks = _PHD_REQUIRED.search(s) if not _ABOUT_OTHERS.search(s) else None
            else:
                asks = re.search(rf"{need}.{{0,60}}{degree}|{degree}.{{0,40}}{need}", s, re.I)
            clause = _clause_of(s, asks.start()) if asks else s
            if asks and not re.search(r"preferred|a plus|not (open|eligible|required)|or equivalent experience", clause, re.I) \
                    and not (_OFFERED_TO.search(clause) and not _DEGREE_HARD.search(clause)):
                return f"requires {name}: \"{_quote(s, asks)}\"", asks[0]
    return None


_YEARS = re.compile(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight|ten)\s*(?:\(\d+\)\s*)?"
                    r"(?:\+|plus|or more)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?\s*years?\b'?"
                    r"(?=.{0,80}\bexperience\b)", re.I)
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10}


# A maximum ("fewer than two years", "up to 2 years", "2 years or less") is not a minimum
_MAX_BEFORE = re.compile(r"(?:fewer than|less than|no more than|not more than|up to|under|at most|"
                         r"(?:a )?max(?:imum)?(?: of)?)\s+(?:about |approximately |roughly )?$", re.I)
_MAX_AFTER = re.compile(r"\s*(?:[\w-]+\s+){0,4}?or (?:less|fewer)\b(?=\s*(?:[.,;:)]|$|of\b|(?:of\s+)?(?:work\s+)?experience\s*(?:[.,;:)]|$)))",
                        re.I)  # "2 years or less of experience", not "2 years ... or less structured"


def _experience(desc):
    """('ineligible' | 'review' | None, reason, matched words) from sentences that ask for years of experience."""
    unsure = None
    for s in _sentences(desc):
        m = _YEARS.search(s)
        if not m:
            continue
        years = _WORDS.get(m[1].lower()) or int(m[1])
        if years < 1:
            continue
        about_the_firm = re.search(r"\b(our|we have|we bring|firm|company|has|with over|for over|history|founded|"
                                   r"combined|collective)\b", s[:m.start()], re.I)
        soft = re.search(r"prefer|a plus|nice to have|ideally|or equivalent", _clause_of(s, m.start()), re.I) or \
            re.search(r"internship", s[m.start():m.end() + 30], re.I)  # "2 years of internship experience"
        asked = re.search(r"requir|minimum|at least|must|qualif|you (have|bring|need)|candidates?|\+|or more",
                          s, re.I) or re.match(r"\W*(\d|one|two|three|four|five)", s, re.I)
        if about_the_firm:
            continue
        if _MAX_BEFORE.search(s[max(0, m.start() - 30):m.start()]) or _MAX_AFTER.match(s, m.end()):
            # a cap first ("up to 2 years ... and at least 3 years"): a later number in the sentence is a person's call
            for later in list(_YEARS.finditer(s))[1:]:
                n = _WORDS.get(later[1].lower()) or int(later[1])
                if n >= 2 and not _MAX_BEFORE.search(s[max(0, later.start() - 30):later.start()]):
                    unsure = unsure or ("review", f"mentions years of experience: \"{_quote(s, later)}\"", later[0])
                    break
            continue
        if years >= 2 and asked and not soft:
            return "ineligible", f"asks for {years}+ years of experience: \"{_quote(s, m)}\"", m[0]
        unsure = unsure or ("review", f"mentions years of experience: \"{_quote(s, m)}\"", m[0])
    return unsure or (None, None, None)


# ---------- class standing, return programs ----------

_NOUN = r"(?:freshm[ae]n|first[- ]years?|sophomores?|juniors?|seniors?)"
_QUAL = r"(?:rising|current(?:ly)?(?:\s+an?)?)"
_STAND = re.compile(rf"\b(?P<q>{_QUAL})\s+(?P<n>{_NOUN})\b", re.I)
_STAND_MORE = re.compile(rf"\s*(?:,|/|&|\band\b|\bor\b)\s*(?:(?:and|or)\s+)?(?:(?P<q>{_QUAL})\s+)?(?P<n>{_NOUN})\b", re.I)
_PENULTIMATE = re.compile(r"\bpenultimate[- ]year(?: students?)?\b|\bjunior year students?\b", re.I)
_ONLY_BEFORE = re.compile(r"\b(?:only|exclusively)(?:\s+(?:open|available|eligible|for|to|is|are|be|a|an|the|students?|"
                          r"who|that|currently))*\s*$", re.I)
# "rising juniors only." / "rising juniors only may apply": a restriction. "rising juniors only receive housing": not.
_ONLY_AFTER = re.compile(r"^\W{0,3}(?:students?\W+)?(?:only|exclusively)\b(?=\s*(?:[.,;)!\]|\-–—(]|$|(?:may|can|are|will be|should)"
                         r"\s+(?:apply|eligible|welcome|be considered|considered)|please\b|need apply|(?:intern\w*|program\w*|analyst|associate|summer|role|position|opportunit\w*|track|cohort)\b))", re.I)


def _standing(qual, noun):
    """Years before graduation in the summer: 1 = rising senior (a current junior), 2 = rising junior..."""
    key = "fre" if noun.lower().startswith("first") else noun.lower()[:3]
    table = {"sop": 3, "jun": 2, "sen": 1} if qual.lower().startswith("rising") else \
        {"fre": 3, "sop": 2, "jun": 1, "sen": 0}
    return table.get(key)


def _standing_mentions(text):
    """[(set of standings the words name, start, end, matched words, says "only")] in one piece of text."""
    out = []
    for m in _STAND.finditer(text):
        found, end = {_standing(m["q"], m["n"])}, m.end()
        while True:
            more = _STAND_MORE.match(text, end)
            if not more:
                break
            found.add(_standing(more["q"] or m["q"], more["n"]))
            end = more.end()
        out.append((found - {None}, m.start(), end))
    for m in _PENULTIMATE.finditer(text):
        out.append(({1}, m.start(), m.end()))
    res = []
    for found, start, end in out:
        only = bool(_ONLY_BEFORE.search(text[:start]) or _ONLY_AFTER.match(text[end:]))
        res.append((found, start, end, text[start:end], only))
    return res


_NEG_BEFORE = re.compile(r"\b(?:(?:no|not|never|excluding|except|other than|without|excludes?)|"
                         r"(?:not\s+(?:open|available|intended|meant)\s+(?:to|for)|not\s+for|closed\s+to))\s+"
                         r"(?:(?:any|the|all|an?)\s+)?$", re.I)
_NEG_AFTER = re.compile(r"^[ \t]*(?:(?:students?|candidates?|applicants?)\s+)?(?:(?:are|is|will be|will|would|shall|may|can|do|does|should)\s+)?"
                        r"(?:not\s+(?:be\s+|being\s+)?(?:eligible|open|considered|accepted|permitted|allowed|able|apply)\b|"
                        r"cannot\s+(?:apply|be considered)\b|can't\s+apply\b|won['\u2019]t\s+be\s+(?:considered|eligible)\b|ineligible\b|excluded\b)", re.I)


def _negated(text, start, end):
    """Is the standing at text[start:end] excluded right where it is named ("no rising seniors",
    "rising seniors are not eligible")? A "no" separated from it by other words doesn't count."""
    return bool(_NEG_BEFORE.search(text[max(0, start - 30):start]) or _NEG_AFTER.match(text[end:end + 40]))


# plain invitation wording: a standing in a sentence without it ("unable to consider", "encouraged to explore our
# other program") is never read as welcome
_INVITE = re.compile(r"\b(?:open to|available to|welcom\w*|eligible|(?:may|can) (?:also )?apply|(?:also )?encouraged to apply|invited to apply"
                     r"|seeking|looking for|designed for|intended for|is for|are for|must be|should be|we hire|recruit\w*)\b",
                     re.I)
# the standing is sent elsewhere, not invited to this job
_NOT_THIS_JOB = re.compile(r"\bfuture (?:opportunit|role|program|position|cycle)|\btalent (?:community|network|pool)"
                           r"|\bother (?:opportunit|roles|programs|positions)|\bnext (?:year|summer|cycle)"
                           r"|\bshould (?:instead )?(?:apply|look|consider)\b|\bapply (?:to|for) (?:our|the) \w+"
                           r"|\bseparate(?:ly)?\b|\binstead\b|\b(?:another|a different|our other)\b|\b(?:for|to|into) our\b"
                           r"|\bexplore\b"
                           # a program named in the same sentence that isn't this one: "eligible for the firm's early
                           # insight program" (a sentence about this job doesn't need to name a program)
                           r"|(?<!this )\b(?:programs?|programmes?|insights?|fellowships?|opportunities|tracks?)\b",
                           re.I)


def _mine_named(text, mine, invite=True):
    """Does the text name the person's own class standing as welcome (not as excluded)?"""
    if _NOT_THIS_JOB.search(text) or _ANY_NEGATION.search(text) or (invite and not _INVITE.search(text)):
        return False  # only plain invitation wording counts as welcome; anything else is a person's call
    return any(mine in f and not _negated(text, st, en) for f, st, en, *_ in _standing_mentions(text))


def _class_standing(title, desc, mine):
    """What the posting says about class standing, for a person who is `mine` years before graduating in the
    program's summer. {"only": (reason, matched) | None, "other": (reason, matched) | None, "mine": bool}."""
    verdict = {"only": None, "other": None, "mine": False}
    mine_any = False  # the person's own standing named anywhere, title included
    units = [(title, True)] + [(s, False) for s in _sentences(desc)]
    for text, is_title in units:
        for found, start, end, words, only in _standing_mentions(text):
            if not found:
                continue
            where = "the title" if is_title else "the posting"
            quote = _quote_span(text, start, end)
            if mine in found and _negated(text, start, end):
                if not verdict["only"]:
                    verdict["only"] = (f"{where} excludes {words.lower()}, and you are one that summer: \"{quote}\"", words)
            elif mine in found and (_NOT_THIS_JOB.search(text) or _ANY_NEGATION.search(text)
                                    or not (is_title or _INVITE.search(text))):
                continue  # "rising seniors: join our talent community": not about this job
            elif mine in found:
                mine_any = True
                verdict["mine"] = verdict["mine"] or not is_title
            elif only and not verdict["only"]:
                verdict["only"] = (f"{where} is only for {words.lower()}, and you are not one that summer: \"{quote}\"", words)
            elif not verdict["other"]:
                verdict["other"] = (f"{where} mentions {words.lower()}; check that your class can apply: \"{quote}\"", words)
    if mine_any and verdict["only"]:  # yours named, but another class "only" too: a person checks (review)
        reason, words = verdict["only"]
        verdict["other"] = (reason.replace(", and you are not one that summer", "; it also names your class, check by hand"),
                            words)
        verdict["only"], verdict["mine"], verdict["conflict"] = None, False, True
    return verdict


_RETURN_TITLE = re.compile(r"\breturn(?:ing)?\s+interns?\b|\bintern(?:ship)?\s+conversion\b|"
                           r"\bconversion\s+(?:program|intern)\w*|\b(?:former|previous)\s+interns?\b", re.I)
_RETURN_ONLY = re.compile(
    r"\b(?:only\s+(?:open\s+|available\s+|eligible\s+)?(?:to|for)|open\s+only\s+to|exclusively\s+(?:for|to))\s+"
    r"(?:our\s+)?(?:former|previous|returning|prior|past)\s+(?:summer\s+)?interns?\b|"
    r"\b(?:return(?:ing)?|former|previous)\s+interns?\s+only\b"
    r"(?!\s+(?:need|needs|have|has|must|should|receive|get|submit|are required)\b)|"
    r"\bmust\s+(?:have\s+)?(?:previously\s+)?(?:interned|completed an internship)\s+(?:with|at)\s+(?:us|the firm)", re.I)


def _return_only(title, desc):
    """(reason, matched) when the text says only people who already interned here can apply."""
    for text in [title] + _sentences(desc):
        m = _RETURN_ONLY.search(text)
        if m:
            return f"only for interns returning to this firm: \"{_quote(text, m)}\"", m[0]
    return None


_RETURN = re.compile(r"(must|required to|expected to|will|plan to|need to) (be )?(return(ing)?( to)?|continu\w+) "
                     r"(to )?(school|university|college|(your |their |a )?(studies|degree|program))|"
                     r"returning to (school|university|college|campus)|"
                     r"(at least )?(one|1|two|2) (more )?(semester|quarter|term|year)s? (remaining|left)"
                     r".{0,60}(after|following)", re.I)
_RECENT = re.compile(r"recent(ly)? (college |university )?graduate[sd]?", re.I)
_NOW = re.compile(r"(immediate(ly)? (start|hire|opening)|start(s|ing)? immediately|available (to start )?immediately)",
                  re.I)


def assess(title, desc, settings):
    title, desc = title or "", (desc or "").strip()
    y, mo = str(settings["graduation"]).split("-")[:2]
    grad = _index(int(y), int(mo))
    intern_years = [int(x) for x in settings.get("internship_years", [])]
    fy, fm = str(settings.get("fulltime_start_from", settings["graduation"])).split("-")[:2]
    kind = job_kind(title, desc)
    season, year = program_start(title, desc)

    def result(status, reason, matched=None):
        reason = " ".join(reason.split())
        status, reason = _guard(status, reason, matched)
        return {"job_kind": kind, "eligibility": status, "eligibility_reason": reason}

    # ----- clear bars -----
    bar = _degree_bar(title, desc)
    if bar:
        return result("ineligible", *bar)
    only_return = _return_only(title, desc)
    if only_return:
        return result("ineligible", *only_return)
    both = f"{title}\n{desc}"
    # class standing that summer, from the person's own graduation year: 1 = rising senior, 2 = rising junior
    final_spring = int(y)
    student_job = kind in ("internship", "off_cycle", "part_time")
    _mine_year = year if year is not None else (intern_years[0] if len(intern_years) == 1 else None)
    _mine = None
    if student_job and _mine_year is not None and season in ("", "summer") and final_spring - _mine_year >= 1:
        _mine = final_spring - _mine_year
    if re.search(r"\b(sophomores?|freshm[ae]n|(?:first|1st)[- ]years?\b(?!\s+(?:analysts?|associates?|bankers?|hires?)))", title, re.I) and \
            not re.search(r"junior|senior|all (class )?years", title, re.I):
        return result("ineligible", "the title is for freshmen or sophomores")
    for s in _sentences(desc):
        soph = re.search(r"(must be|only|open (only )?to|exclusively for|for) (a |current |rising )*sophomores?\b", s, re.I)
        if soph and not re.search(r"junior|senior|and above", s, re.I):
            if _mine is not None and any(_mine_named(t, _mine) for t in [title] + _sentences(desc)):
                return result("review", f"sophomores only, but the posting also names your class; check by hand: "
                              f"\"{_quote(s, soph)}\"", soph[0])
            return result("ineligible", f"sophomores only: \"{_quote(s, soph)}\"", soph[0])
    rescued = []
    verdicts = graduation_verdicts(both, grad, _mine, rescued)
    includes = any(verdicts)
    if verdicts and not includes:
        return result("ineligible", "the stated graduation dates don't include your graduation month")
    if rescued and sum(bool(v) for v in verdicts) <= len(rescued):  # only the "or <your standing>" kept you in
        return result("review", "check by hand: the graduation dates don't include yours, but the posting also "
                      f"names your class standing: \"{rescued[0][:140]}\"")
    experience, why, why_words = _experience(desc)
    if experience == "ineligible":
        return result("ineligible", why, why_words)

    student_job = kind in ("internship", "off_cycle", "part_time")
    now_job = kind in ("full_time", "rotational")
    final_spring = int(y)
    late_internship = student_job and year is not None and (
        year > final_spring or (year == final_spring and season in ("summer", "fall")))
    mine = _mine if _mine is not None and (not intern_years or _mine_year in intern_years) else None
    standing = _class_standing(title, desc, mine) if mine is not None else \
        {"only": None, "other": None, "mine": False}
    if standing["only"]:
        return result("ineligible", *standing["only"])
    if late_internship:  # starts after graduation: only if graduates are explicitly welcome
        if _RETURN.search(desc):
            return result("ineligible", "an internship after you graduate that expects you to return to school")
        if re.search(r"\b(penultimate|sophomores?|rising (juniors?|seniors?)|current (juniors?|sophomores?))\b",
                     both, re.I):
            return result("ineligible", "aimed at students who graduate later than you")
    if student_job and year == final_spring and season in ("spring", "winter") and _RETURN.search(desc):
        return result("ineligible", "expects you to return to school after your final semester")
    if student_job and year is not None and year < min(intern_years or [year]):
        return result("ineligible", f"a {season} {year} program, before your recruiting window".replace("  ", " "))
    if now_job and _NOW.search(both) and not re.search(r"students? (are )?(welcome|may|can|eligible)", desc, re.I):
        return result("ineligible", "asks for an immediate full-time start, before you graduate")
    if now_job and year is not None:
        starts_early = _index(year, SEASONS.get(season, (12, 12))[1] if season else 12) < _index(int(fy), int(fm))
        if starts_early and not includes:
            return result("ineligible", f"a full-time {year} start is before you graduate")
        if year > int(fy) and not includes:
            return result("review", f"a {year} full-time program; check that your class can apply")

    # ----- nothing rules it out: is there evidence that includes the person? -----
    if _RETURN_TITLE.search(title):
        return result("review", "for interns returning to this firm")
    if not desc:
        return result("review", "no job description to check")
    if not student_job and re.search(r"\bmanager\b(?! (research|selection))|\bprincipal\b(?! (invest|finance|strateg))|"
                                     r"\b(II|III|IV)\b", title, re.I):
        return result("review", "the title suggests experience may be needed")
    if student_job and re.search(r"(?<!under)(?<!under-)\bgraduate (summer )?intern", title, re.I) \
            and not re.search(r"under-?graduate|bachelor", f"{title} {desc}", re.I):
        return result("review", "may be an internship for graduate students")
    if experience == "review":
        return result("review", why)
    if kind in ("fellowship", "early_career"):
        return result("review", "a fellowship or early career program: check its own eligibility rules")
    if kind == "unknown":
        return result("review", "can't tell what kind of job this is")
    if late_internship:
        if includes or _RECENT.search(desc):
            if intern_years and year not in intern_years:
                return result("review", f"accepts your graduation date, but summer {year} isn't a year you recruit for")
            return result("eligible", "accepts your graduation date or recent graduates")
        return result("review", "an internship after you graduate that doesn't say whether graduates can apply")
    if student_job:
        if year is None:
            return result("review", "no program year found")
        if standing.get("conflict"):  # yours named next to an "only" for another class: never eligible
            return result("review", standing["other"][0])
        if includes and intern_years and year not in intern_years:
            return result("review", f"the dates include yours, but summer {year} isn't a year you recruit for")
        if includes:
            return result("eligible", "the stated graduation dates include yours")
        if standing["other"] and not standing["mine"]:
            return result("review", standing["other"][0])
        if standing["mine"] and _GRAD.search(desc) and not verdicts:  # dates there but unread: a person checks
            return result("review", "names your class, but the graduation dates couldn't be read; check by hand")
        if standing["mine"] and intern_years and year in intern_years:
            return result("eligible", f"for your class year in summer {year}")
        if _GRAD.search(desc) and not verdicts:  # graduation wording there but unread: a person checks
            return result("review", "the graduation dates couldn't be read; check by hand")
        if kind == "off_cycle" and year in intern_years and \
                re.search(r"\b(all )?undergraduates?\b|undergraduate students?", desc, re.I):
            return result("eligible", f"an off-cycle {year} role open to undergraduates")
        return result("review", "doesn't clearly say that your class can apply")
    if includes:
        return result("eligible", "the stated graduation dates include yours")
    return result("review", "a full-time role that doesn't say your graduating class can apply")

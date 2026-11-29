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
"""
import re

KINDS = ("internship", "off_cycle", "part_time", "full_time", "rotational", "fellowship",
         "early_career", "unknown")

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
SEASONS = {"winter": (1, 3), "spring": (1, 6), "summer": (5, 8), "fall": (8, 12), "autumn": (8, 12)}
_MONTH = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?")
_WHEN = re.compile(rf"\b(?:(?P<word>{_MONTH}|winter|spring|summer|fall|autumn)\b\.?,?\s*(?:of\s+)?)?"
                   rf"(?P<year>20[2-3]\d)\b", re.I)


def _index(year, month):
    return year * 12 + month - 1


def _span(word, year):
    """(first month, last month) covered by 'May 2028', 'Spring 2028' or just '2028'."""
    year, word = int(year), (word or "").lower()
    if not word:
        return _index(year, 1), _index(year, 12)
    if word in SEASONS:
        a, b = SEASONS[word]
        return _index(year, a), _index(year, b)
    m = MONTHS[word[:3]]
    return _index(year, m), _index(year, m)


def _sentences(text):
    text = re.sub(rf"\b({_MONTH})\.", r"\1", text or "", flags=re.I)  # "Dec. 2027" is not two sentences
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


def graduation_verdicts(text, grad):
    """For every sentence that states graduation dates: True if it includes `grad`, else False."""
    out = []
    for s in _sentences(text):
        if not _GRAD.search(s):
            continue
        s = _without_program_dates(s)
        found = list(_WHEN.finditer(s))
        if not found:
            continue
        spans = [_span(m["word"], m["year"]) for m in found]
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
        elif len(found) >= 2 and _is_range(s, found):
            out.append(min(a for a, _ in spans) <= grad <= max(b for _, b in spans))
        else:  # a list of allowed dates: "2029 or 2030", "Class of 2028"
            out.append(any(a <= grad <= b for a, b in spans))
    return out


def _is_range(sentence, found):
    gap = sentence[found[0].end():found[1].start()]
    if re.fullmatch(r"\s*(-|–|—|to|through|thru|until)\s*", gap, re.I):
        return True
    return bool(re.fullmatch(r"\s*and\s*", gap, re.I)
                and re.search(r"\bbetween\b", sentence[:found[0].start()], re.I))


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


def _degree_bar(title, desc):
    if re.search(r"\bMBA\b", title) and not re.search(r"under ?grad|bachelor|non-?MBA", title, re.I):
        return "the title says MBA"
    if re.search(r"\bPh\.?D\b", title, re.I):
        return "the title says PhD"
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
                asks = _PHD_REQUIRED.search(s) and not _ABOUT_OTHERS.search(s)
            else:
                asks = re.search(rf"{need}.{{0,60}}{degree}|{degree}.{{0,40}}{need}", s, re.I)
            if asks and not re.search(r"preferred|a plus|not (open|eligible|required)|or equivalent experience", s, re.I):
                return f"requires {name}: \"{s[:140]}\""
    return None


_YEARS = re.compile(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight|ten)\s*(?:\(\d+\)\s*)?"
                    r"(?:\+|plus|or more)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?\s*years?\b'?"
                    r"(?=.{0,80}\bexperience\b)", re.I)
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10}


def _experience(desc):
    """('ineligible' | 'review' | None, reason) from sentences that ask for years of experience."""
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
        soft = re.search(r"prefer|a plus|nice to have|ideally|or equivalent|internship", s, re.I)
        asked = re.search(r"requir|minimum|at least|must|qualif|you (have|bring|need)|candidates?|\+|or more",
                          s, re.I) or re.match(r"\W*(\d|one|two|three|four|five)", s, re.I)
        if about_the_firm:
            continue
        if years >= 2 and asked and not soft:
            return "ineligible", f"asks for {years}+ years of experience: \"{s[:140]}\""
        unsure = unsure or ("review", f"mentions years of experience: \"{s[:140]}\"")
    return unsure or (None, None)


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

    def result(status, reason):
        return {"job_kind": kind, "eligibility": status, "eligibility_reason": " ".join(reason.split())}

    # ----- clear bars -----
    bar = _degree_bar(title, desc)
    if bar:
        return result("ineligible", bar)
    both = f"{title}\n{desc}"
    if re.search(r"\b(sophomores?|freshm[ae]n|first[- ]years?)\b", title, re.I) and \
            not re.search(r"junior|senior|all (class )?years", title, re.I):
        return result("ineligible", "the title is for freshmen or sophomores")
    for s in _sentences(desc):
        if re.search(r"(must be|only|open (only )?to|exclusively for|for) (a |current |rising )*sophomores?\b", s, re.I) \
                and not re.search(r"junior|senior|and above", s, re.I):
            return result("ineligible", f"sophomores only: \"{s[:140]}\"")
    verdicts = graduation_verdicts(both, grad)
    includes = any(verdicts)
    if verdicts and not includes:
        return result("ineligible", "the stated graduation dates don't include your graduation month")
    experience, why = _experience(desc)
    if experience == "ineligible":
        return result("ineligible", why)

    student_job = kind in ("internship", "off_cycle", "part_time")
    now_job = kind in ("full_time", "rotational")
    final_spring = int(y)
    late_internship = student_job and year is not None and (
        year > final_spring or (year == final_spring and season in ("summer", "fall")))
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
    juniors = re.search(r"\b(current(ly a)? juniors?|rising seniors?|penultimate[- ]year|junior year students?)\b",
                        desc, re.I)
    if late_internship:
        if includes or _RECENT.search(desc):
            return result("eligible", "accepts your graduation date or recent graduates")
        return result("review", "an internship after you graduate that doesn't say whether graduates can apply")
    if student_job:
        if year is None:
            return result("review", "no program year found")
        if includes:
            return result("eligible", "the stated graduation dates include yours")
        if juniors and year in intern_years and season in ("", "summer"):
            return result("eligible", f"for juniors in summer {year}")
        if kind == "off_cycle" and year in intern_years and \
                re.search(r"\b(all )?undergraduates?\b|undergraduate students?", desc, re.I):
            return result("eligible", f"an off-cycle {year} role open to undergraduates")
        return result("review", "doesn't clearly say that your class can apply")
    if includes:
        return result("eligible", "the stated graduation dates include yours")
    return result("review", "a full-time role that doesn't say your graduating class can apply")

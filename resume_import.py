"""M6: read a resume PDF once, in memory, and offer its details as a preview the person confirms.

The PDF is never written to disk and never uploaded: it is read from the person's own resume_path or from a
base64 upload in the request, parsed with pypdf in this process, and dropped. Nothing is saved except the
fields the person ticked, and only into blank profile fields (basics through web.save_profile_basics,
`experience:` through profile_edit, and only when it has no real entry yet).

Routes (webext.ROUTES): POST /api/profile/import-resume (preview), POST /api/profile/import-resume/apply.
Never imports paths.py. Apply is refused (409) during a run.
"""
import base64
import binascii
import io
import re
from pathlib import Path

from webext import Conflict

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 6
FIELDS = ("first_name", "last_name", "email", "phone", "linkedin", "school", "major", "grad_month", "grad_year", "gpa")
PROFILE_KEY = {"linkedin": "linkedin_url"}  # parse() key -> profile.yaml key
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
MON = {m[:3].lower(): i + 1 for i, m in enumerate(MONTHS)}
MON_RE = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
DATE_RE = rf"(?:{MON_RE}\s+\d{{4}}|\d{{1,2}}/\d{{4}}|\d{{4}})"
RANGE_RE = re.compile(rf"({DATE_RE})\s*(?:-|–|—|to)\s*({DATE_RE}|Present|Current|Now)", re.I)
HEADINGS = ("education", "experience", "work experience", "professional experience", "relevant experience",
            "skills", "activities", "leadership", "projects", "interests", "honors", "awards", "certifications",
            "involvement", "leadership experience", "extracurricular activities", "additional information",
            "skills & interests", "skills and interests", "additional")
EXP_HEADINGS = ("experience", "work experience", "professional experience", "relevant experience")
ROLE_WORDS = re.compile(r"\b(intern|analyst|associate|assistant|manager|director|engineer|researcher|trader|"
                        r"developer|consultant|fellow|clerk|officer|coordinator|representative|summer)\b", re.I)


def text_of(source):
    """Text of a PDF given a path or bytes. Local only (pypdf); refuses files over 10 MB."""
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
    else:
        p = Path(source)
        if p.stat().st_size > MAX_BYTES:
            raise ValueError("That resume is over 10 MB.")
        data = p.read_bytes()
    if len(data) > MAX_BYTES:
        raise ValueError("That resume is over 10 MB.")
    if not data.startswith(b"%PDF"):
        raise ValueError("That isn't a PDF.")
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("That PDF is password protected.")
        return "\n".join((pg.extract_text() or "") for pg in reader.pages[:MAX_PAGES])
    except ValueError:
        raise
    except Exception:
        raise ValueError("That PDF couldn't be read.")


def _heading(line):
    s = re.sub(r"[^A-Za-z& ]", "", line).strip().lower()
    return s if s in HEADINGS else None


def _mm(d):
    """'Jun 2025' / '6/2025' / '2025' -> 'MM/YYYY' (year only stays 'YYYY')."""
    d = d.strip().rstrip(".")
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", d)
    if m:
        return f"{int(m.group(1)):02d}/{m.group(2)}"
    m = re.fullmatch(rf"({MON_RE})\s+(\d{{4}})", d, re.I)
    if m:
        return f"{MON[m.group(1).rstrip('.')[:3].lower()]:02d}/{m.group(2)}"
    return d


def _sections(lines):
    out, cur = {"": []}, ""
    for l in lines:
        h = _heading(l)
        if h:
            cur = h
            out.setdefault(cur, [])
        else:
            out[cur].append(l)
    return out


def _name(lines, conf):
    for l in lines[:5]:
        s = l.strip()
        if not s or "@" in s or re.search(r"\d", s) or _heading(s):
            continue
        words = re.sub(r"[^A-Za-z.'\- ]", " ", s).split()
        words = [w for w in words if not re.fullmatch(r"[A-Za-z]\.?", w)]  # drop middle initials
        if 2 <= len(words) <= 4:
            conf["first_name"] = conf["last_name"] = "high" if len(words) == 2 else "low"
            return words[0].title() if words[0].isupper() else words[0], words[-1].title() if words[-1].isupper() else words[-1]
        break
    return "", ""


def _education(edu, whole, fields, conf):
    text = "\n".join(edu) if edu else whole
    m = re.search(r"^(.*\b(?:University|College|Institute of Technology|Institute|School of [A-Z]\w+)\b[^,\n|]*)", text, re.M)
    if m:
        school = m.group(1).strip(" ,|-–")
        school = re.sub(rf"\s*(?:{DATE_RE}).*$", "", school).strip(" ,|-–")
        if school:
            fields["school"] = school
            conf["school"] = "high" if edu else "low"
    m = re.search(r"\b(?:Bachelor|B\.?\s?S\.?|B\.?\s?A\.?|BBA|B\.?S\.?B\.?A\.?)\b[^\n,|]*?\b(?:of|in)\s+(?:Science|Arts)?\s*(?:in\s+)?"
                  r"([A-Z][A-Za-z&/ ]+?)(?=\s*(?:,|\||\n|\(|Expected|Anticipated|Graduat|Minor|$|"
                  + MON_RE + r"|\d))", text)
    if not m:
        m = re.search(r"\b(?:Major|Concentration)s?\s*:\s*([A-Z][A-Za-z&/ ]+?)(?=\s*(?:,|\||\n|$))", text)
    if m:
        fields["major"] = m.group(1).strip()
        conf["major"] = "high" if edu else "low"
    m = re.search(rf"(?:Expected|Anticipated|Graduat\w*|Class of)[^\n\d]*?({MON_RE})?\s*(\d{{4}})", text, re.I)
    if m:
        fields["grad_year"] = m.group(2)
        conf["grad_year"] = "high"
        if m.group(1):
            fields["grad_month"] = MONTHS[MON[m.group(1).rstrip(".")[:3].lower()] - 1]
            conf["grad_month"] = "high"
    m = re.search(r"\bGPA\s*[:\-]?\s*([0-4]\.\d{1,2})(?:\s*/\s*4(?:\.0+)?)?", text, re.I)
    if m:
        fields["gpa"] = m.group(1)
        conf["gpa"] = "high"


def _experience(lines):
    entries, cur = [], None

    def finish():
        if cur and (cur["title"] or cur["company"]):
            cur["description"] = " ".join(cur.pop("_bullets")).strip()
            cur.pop("_hdr", None)
            entries.append(cur)

    for l in lines:
        s = l.strip()
        if not s:
            continue
        bullet = s[0] in "•-*▪●·–"
        if bullet:
            if cur is not None:
                cur["_bullets"].append(s.lstrip("•-*▪●·– ").strip())
            continue
        if cur is not None and cur["_bullets"] and s[0].islower():
            cur["_bullets"][-1] += " " + s  # a wrapped bullet line
            continue
        if cur is None or cur["_bullets"]:
            finish()
            cur = {"title": "", "company": "", "location": "", "start": "", "end": "", "_bullets": [], "_hdr": 0}
        m = RANGE_RE.search(s)
        if m:
            cur["start"] = _mm(m.group(1))
            end = m.group(2)
            cur["end"] = "" if end.lower() in ("present", "current", "now") else _mm(end)
            s = (s[:m.start()] + s[m.end():]).strip(" ,|-–")
            if not s:
                continue
        cur["_hdr"] += 1
        if cur["_hdr"] > 3:
            cur["_bullets"].append(s)
            continue
        role = bool(ROLE_WORDS.search(s))
        if not cur["title"] and not cur["company"]:
            if role:
                cur["title"] = s
                continue
        elif not cur["title"] and role:
            cur["title"] = s
            continue
        if not cur["company"]:
            parts = [p.strip() for p in s.split(",", 1)]
            cur["company"] = parts[0]
            if len(parts) > 1:
                cur["location"] = parts[1]
        elif not cur["location"]:
            cur["location"] = s
    finish()
    return entries[:8]


def parse(text):
    """{fields, experience, confidence}. Anything not found is "" (or missing from confidence)."""
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.splitlines()]
    lines = [l for l in lines if l]
    fields = {k: "" for k in FIELDS}
    conf = {}
    fields["first_name"], fields["last_name"] = _name(lines, conf)
    m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    if m:
        fields["email"], conf["email"] = m.group(0), "high"
    m = re.search(r"(?<!\d)(?:\+?1[\s.-]?)?\(?(\d{3})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})(?!\d)", text)
    if m:
        fields["phone"], conf["phone"] = f"({m.group(1)}) {m.group(2)}-{m.group(3)}", "high"
    m = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/([A-Za-z0-9\-_%]+)", text, re.I)
    if m:
        fields["linkedin"], conf["linkedin"] = f"https://www.linkedin.com/in/{m.group(1)}", "high"
    secs = _sections(lines)
    _education(secs.get("education", []), text, fields, conf)
    exp = []
    for h in EXP_HEADINGS:
        if h in secs:
            exp = _experience(secs[h])
            break
    return {"fields": fields, "experience": exp, "confidence": conf}


# ---------- routes ----------

def _upload(args):
    data = args.get("data")
    if not data:
        return None
    if len(str(data)) > MAX_BYTES * 4 // 3 + 8:
        raise ValueError("That resume is over 10 MB.")
    try:
        return base64.b64decode(str(data), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("That file couldn't be read.")


def _current(web, name):
    info = web.profile_info(name)
    cur = {}
    for k in FIELDS:
        v = info["basics"].get(PROFILE_KEY.get(k, k), "")
        cur[k] = "" if v is None else str(v).strip()
    gm = _raw_prof(web, name).get("grad_month")  # not part of the basics the page shows
    cur["grad_month"] = "" if gm is None else str(gm).strip()
    return info, cur


def _raw_prof(web, name):
    import yaml
    f = web.folder(name) / "profile.yaml"
    try:
        d = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except Exception:
        d = {}
    return d if isinstance(d, dict) else {}


def _has_experience(prof):
    ex = prof.get("experience")
    return isinstance(ex, list) and any(isinstance(e, dict) and (str(e.get("title") or "").strip() or
                                                                 str(e.get("company") or "").strip()) for e in ex)


def handle_preview(web, name, args):
    blob = _upload(args)
    source = "upload"
    if blob is None:
        prof = _raw_prof(web, name)
        p = web.resolve_file(name, prof.get("resume_path"))
        if not p or not Path(p).exists():
            raise ValueError("Choose a resume PDF first, or add one in Profile.")
        source = "profile"
        text = text_of(p)
    else:
        text = text_of(blob)
    if len(text.strip()) < 40:
        raise ValueError("No text found in that PDF. It may be a scan.")
    out = parse(text)
    _, cur = _current(web, name)
    out["current"] = cur
    out["experience_empty"] = not _has_experience(_raw_prof(web, name))
    out["source"] = source
    return out


def handle_apply(web, name, args):
    fields = args.get("fields") or {}
    if not isinstance(fields, dict) or any(k not in FIELDS for k in fields):
        raise ValueError("Pick fields from the list.")
    exp = args.get("experience") or []
    if not isinstance(exp, list):
        raise ValueError("Experience must be a list.")
    with web.LOCK:
        if web.active(name):
            raise Conflict("A run is going for this person. Import after it ends.")
        info, cur = _current(web, name)
        saved, skipped = [], []
        values = {k: ("" if v is None else str(v)) for k, v in info["basics"].items()}
        extra = {}
        for k, v in fields.items():
            v = str(v or "").strip()
            if not v:
                continue
            if cur[k]:
                skipped.append(k)  # never overwrite a filled field
                continue
            if k == "grad_month":
                if v not in MONTHS:
                    raise ValueError("Check graduation month and try again.")
                extra["grad_month"] = v
            else:
                values[PROFILE_KEY.get(k, k)] = v
            saved.append(k)
        if saved:
            values.update(extra)
            values["accept_terms"] = bool(info["basics"].get("accept_terms"))
            web.save_profile_basics(name, values)
        wrote_exp = 0
        if exp:
            raw = (web.folder(name) / "profile.yaml").read_text(encoding="utf-8")
            if _has_experience(_raw_prof(web, name)):
                skipped.append("experience")
            else:
                import profile_edit
                new = profile_edit.set_experience(raw, exp)
                if new != raw:
                    web.save_profile(name, new)
                    wrote_exp = len(exp)
    return {"saved": saved, "skipped": skipped, "experience": wrote_exp, "profile": web.profile_info(name)}

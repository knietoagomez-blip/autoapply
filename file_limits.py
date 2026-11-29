"""T15: file size and type limits on upload boxes. Does not import paths.py.

An upload box can say what it takes: the input's `accept` attribute (".pdf,.docx"), or words next to it
("PDF only", "Accepted formats: DOC, DOCX", "Max file size 1MB"). The file to upload is the first of
<kind>_path and then <kind>_alt_paths (profile.yaml) that fits. When none fits, the box is left empty and
the run pauses once, so the person uploads a file that works. No limits shown = upload as before.
"""
import re
from pathlib import Path

ALT_KEYS = {"resume": "resume_alt_paths", "transcript": "transcript_alt_paths", "cover": "cover_letter_alt_paths"}
EXTS = ("pdf", "docx", "doc", "rtf", "txt", "odt", "png", "jpg", "jpeg")
MIME = {"application/pdf": "pdf", "application/msword": "doc", "text/plain": "txt", "application/rtf": "rtf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
        "image/png": "png", "image/jpeg": "jpg"}
_UNIT = {"kb": 1024, "k": 1024, "mb": 1024 ** 2, "m": 1024 ** 2, "megabytes": 1024 ** 2, "megabyte": 1024 ** 2,
         "kilobytes": 1024, "kilobyte": 1024, "gb": 1024 ** 3}
SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(kb|mb|gb|megabytes?|kilobytes?)\b", re.I)
SIZE_WORDS = re.compile(r"max|maximum|limit|up to|no (larger|bigger|more) than|less than|not exceed|under|size", re.I)
TYPE_WORDS = re.compile(r"\bonly\b|accepted|allowed|supported|acceptable|formats?|file types?|must be (a|an|in)", re.I)
_EXT_WORD = re.compile(r"(?<![\w/])\.?(" + "|".join(EXTS) + r")\b", re.I)


def from_accept(accept):
    """Extensions from an accept attribute, or None when it says nothing useful."""
    out = set()
    for part in str(accept or "").split(","):
        p = part.strip().lower()
        if p.startswith("."):
            out.add(p[1:])
        elif p in MIME:
            out.add(MIME[p])
        elif p in ("image/*",):
            out.update({"png", "jpg", "jpeg"})
    return out or None


def limits(text, accept=None):
    """(allowed extensions or None, max bytes or None) from the box's accept attribute and nearby words."""
    t = " ".join(str(text or "").split())
    allowed = from_accept(accept)
    for sentence in re.split(r"(?<=[.;!?])\s+|\n", t):
        if TYPE_WORDS.search(sentence):
            found = {m.group(1).lower() for m in _EXT_WORD.finditer(sentence)}
            if found:
                allowed = found if allowed is None else (allowed & found) or found
    if allowed and "jpg" in allowed:
        allowed.add("jpeg")
    biggest = None
    for m in SIZE.finditer(t):
        before = t[max(0, m.start() - 40):m.start()]
        after = t[m.end():m.end() + 15]
        if SIZE_WORDS.search(before) or re.search(r"max|limit", after, re.I):
            n = int(float(m.group(1)) * _UNIT[m.group(2).lower()])
            biggest = n if biggest is None else min(biggest, n)
    return allowed, biggest


def candidates(kind, profile, first=None):
    """first (R16, a per-desk resume) goes before resume_path for the resume box only."""
    main = profile.get({"resume": "resume_path", "transcript": "transcript_path",
                        "cover": "cover_letter_path"}[kind])
    alts = profile.get(ALT_KEYS[kind]) or []
    if isinstance(alts, str):
        alts = [alts]
    out = [str(p) for p in [main, *alts] if p]
    if first and kind == "resume":
        out = [str(first)] + [p for p in out if p != str(first)]
    return out


def fits(path, allowed, max_bytes):
    p = Path(path)
    if not p.exists():
        return False
    if allowed and p.suffix.lower().lstrip(".") not in allowed:
        return False
    return not (max_bytes and p.stat().st_size > max_bytes)


def pick(kind, profile, allowed, max_bytes, first=None):
    """(path to upload or None, why none fits or None)."""
    files = [p for p in candidates(kind, profile, first) if Path(p).exists()]
    if not files:
        return None, None
    for p in files:
        if fits(p, allowed, max_bytes):
            return p, None
    want = []
    if allowed:
        want.append(" / ".join(sorted(e.upper() for e in allowed if e != "jpeg")) + " only")
    if max_bytes:
        want.append(f"max {human(max_bytes)}")
    have = ", ".join(f"{Path(p).name} ({human(Path(p).stat().st_size)})" for p in files)
    return None, f"{kind}: the box takes {', '.join(want)}; you have {have}"


def human(n):
    return f"{n / 1024 ** 2:.1f} MB" if n >= 1024 ** 2 else f"{max(1, round(n / 1024))} KB"


# ---------- pausing ----------

HELD, ASKED = [], set()


def reset():
    HELD.clear()
    ASKED.clear()


def hold(why):
    if why not in HELD:
        HELD.append(why)


def ask_held(page, pause, step):
    if not HELD:
        return []
    here = step()
    new = [w for w in HELD if (here, w) not in ASKED]
    HELD.clear()
    if not new:
        return []
    ASKED.update((here, w) for w in new)
    pause(page, "No file of yours fits these upload boxes:\n"
          + "".join(f"      - {w}\n" for w in new)
          + "    Upload a file that fits in the browser (or add one under <kind>_alt_paths in profile.yaml), "
            "DON'T click Next or Submit, the script will go on.")
    return new

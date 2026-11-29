"""T6: saved essay answers. Does not import paths.py.

profile.yaml:
  essays:
    - keywords: ["why", "interest"]          # every keyword must be in the question
      answer: "I want to work in ..."
      short: "Shorter version for tight limits"   # optional
    - match: "tell us about yourself|introduce yourself"   # or a regex instead of keywords
      answer: "..."

The essay whose keywords all appear wins; with several, the one with the most keywords. The answer is
cut to the box's limit (maxlength, or "250 words" / "500 characters" in the question), at a sentence end
when possible, and `short` is used when the full answer doesn't fit. When the profile has essays and none
matches an essay box, the run pauses so the person writes it. No essays in the profile = nothing changes.
"""
import re

import placeholders


def configured(profile):
    return [e for e in ((profile or {}).get("essays") or []) if isinstance(e, dict) and e.get("answer")]


def _keyword_hit(word, text):
    # "interest" also matches "interested" / "interests"; a keyword can be a phrase
    return re.search(r"(?<!\w)" + re.escape(str(word).strip()), text, re.I) is not None


def find(question, profile):
    """The saved essay for this question, or None."""
    q = " ".join(str(question or "").split())
    best, best_score = None, 0
    for e in configured(profile):
        words = [w for w in (e.get("keywords") or []) if str(w).strip()]
        if isinstance(e.get("keywords"), str):
            words = [e["keywords"]]
        if e.get("match"):
            score = 100 if re.search(e["match"], q, re.I) else 0  # an explicit regex beats keywords
        elif words and all(_keyword_hit(w, q) for w in words):
            score = len(words)
        else:
            score = 0
        if score > best_score:
            best, best_score = e, score
    return best


WORDS = re.compile(r"(\d[\d,]*)\s*(?:-\s*\d[\d,]*\s*)?words?\b", re.I)
CHARS = re.compile(r"(\d[\d,]*)\s*(?:characters?|chars?)\b", re.I)


def limits(text, maxlength=None):
    """(max characters, max words) from the box's maxlength and wording like '250 words max'."""
    chars = None
    try:
        if maxlength and int(maxlength) > 0:
            chars = int(maxlength)
    except (TypeError, ValueError):
        pass
    t = text or ""
    m = CHARS.search(t)
    if m:
        n = int(m.group(1).replace(",", ""))
        chars = min(chars, n) if chars else n
    m = WORDS.search(t)
    words = int(m.group(1).replace(",", "")) if m else None
    return chars, words


def _cut_words(text, words):
    parts = text.split()
    return text if len(parts) <= words else " ".join(parts[:words])


def trim(text, chars=None, words=None):
    """Cut to the limits, ending on a full sentence when one fits, else on a whole word."""
    text = " ".join(str(text).split()) if "\n" not in str(text) else str(text).strip()
    out = text
    if words:
        out = _cut_words(out, words)
    if chars and len(out) > chars:
        out = out[:chars]
        if not text[len(out):len(out) + 1].isspace() and " " in out:
            out = out[:out.rfind(" ")]  # don't end mid-word
    if out != text:
        ends = [m.end() for m in re.finditer(r"[.!?](?=\s|$)", out)]
        if ends and ends[-1] >= len(out) * 0.5:
            out = out[:ends[-1]]
    return out.rstrip()


def fits(text, chars=None, words=None):
    return (not chars or len(text) <= chars) and (not words or len(text.split()) <= words)


PROBLEMS = {}  # question -> why a matching essay couldn't be filled (R10 placeholders)


def problem(question):
    return PROBLEMS.get(" ".join(str(question or "").split()))


def answer_for(question, profile, maxlength=None):
    """The text to type, or None when no saved essay matches or its {placeholders} can't be filled
    (problem(question) then says why). Placeholders are filled BEFORE the length cut."""
    e = find(question, profile)
    key = " ".join(str(question or "").split())
    PROBLEMS.pop(key, None)
    if e is None:
        return None
    chars, words = limits(question, maxlength)
    full, short = str(e["answer"]).strip(), str(e.get("short") or "").strip()
    if placeholders.has(full) or placeholders.has(short):
        full, why = placeholders.fill(full)
        if why is None and short:
            short, why = placeholders.fill(short)
        if why is not None or full is None:
            PROBLEMS[key] = why or "placeholder"
            return None
    if short and not fits(full, chars, words):
        return trim(short, chars, words)
    return trim(full, chars, words)


QUESTIONY = re.compile(r"\?|^\W*(why|what|how|describe|tell|explain|share|discuss|please (describe|explain|tell|share|provide)|"
                       r"in (\d+|a few|one|two|three) (words|sentences)|briefly)\b", re.I)


def looks_like_essay(question):
    q = " ".join(str(question or "").split())
    return len(q) >= 20 and bool(QUESTIONY.search(q))


# ---------- pausing for essays nobody wrote yet ----------

HELD, ASKED = [], set()


def reset():
    HELD.clear()
    ASKED.clear()
    PROBLEMS.clear()
    _WHY.clear()


_WHY = {}  # held question -> reason shown in the pause (placeholder problems only)


def hold(question, reason=None):
    q = " ".join(str(question).split())
    if q not in HELD:
        HELD.append(q)
    if reason:
        _WHY[q] = reason


def ask_held(page, pause, step):
    """One pause listing the essay boxes with no saved answer on this step (each step asked once)."""
    if not HELD:
        return []
    here = step()
    new = [q for q in HELD if (here, q) not in ASKED]
    HELD.clear()
    if not new:
        return []
    ASKED.update((here, q) for q in new)
    pause(page, "No saved essay matches these questions:\n"
          + "".join(f"      - {q[:160]}" + (f" ({_WHY[q]})" if q in _WHY else "") + "\n" for q in new)
          + "    Write them in the browser (or add them under essays: in profile.yaml), "
            "DON'T click Next or Submit, the script will go on.")
    return new

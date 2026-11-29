"""T11: date fields. Does not import paths.py.

Fills, when the question is one we know the answer to:
  - <input type="date"> and <input type="month">
  - text boxes whose placeholder shows the format (MM/DD/YYYY, MM/YYYY, YYYY-MM-DD...)
  - separate Month / Day / Year dropdowns
Known questions: graduation date (grad_month + grad_year) and internship start / availability date
(available_from). Anything else (date of birth...) is left for the person. Calendar-only popups that
have no typeable box are not handled yet.
"""
import calendar
import datetime
import re

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS["sept"] = 9

GRAD_Q = re.compile(r"graduat|degree (completion|conferr|award)|expected (completion|end)", re.I)
START_Q = re.compile(r"(available|availability|earliest|desired|preferred|internship|intended) (start|to start)|"
                     r"start date.{0,30}(available|internship)|date (you are )?available|availability date|when can you start", re.I)
NOT_Q = re.compile(r"birth|dob\b|today|signature|expir|issue date|end date of (employment|work)", re.I)


def parse(value):
    """A date from '06/01/2027', '2027-06-01', 'June 1, 2027', 'June 2027' or a date object. None if unclear."""
    if isinstance(value, datetime.date):
        return value
    t = str(value or "").strip()
    if not t:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", t)
    if m:
        return _mk(int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", t)
    if m:
        return _mk(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{4})", t)
    if m:
        return _mk(int(m.group(2)), int(m.group(1)), 1)
    m = re.fullmatch(r"([A-Za-z]+)\.?\s+(?:(\d{1,2}),?\s+)?(\d{4})", t)
    if m and m.group(1).lower() in MONTHS:
        return _mk(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2) or 1))
    return None


def _mk(y, mo, d):
    try:
        return datetime.date(y, mo, d)
    except ValueError:
        return None


def grad_date(profile):
    y = str((profile or {}).get("grad_year") or "").strip()
    if not y.isdigit():
        return None
    mo = MONTHS.get(str((profile or {}).get("grad_month") or "May").strip().lower(), 5)
    return datetime.date(int(y), mo, 1)


def wanted(question, profile):
    """The date this question asks for, or None when it isn't one we know."""
    q = " ".join(str(question or "").split())
    if not q or NOT_Q.search(q):
        return None
    if GRAD_Q.search(q):
        return grad_date(profile)
    if START_Q.search(q):
        return parse((profile or {}).get("available_from"))
    return None


def formatted(d, placeholder):
    """d written the way the placeholder shows (MM/DD/YYYY by default)."""
    ph = str(placeholder or "").strip()
    p = ph.upper()
    if re.fullmatch(r"YYYY-MM-DD", p):
        return d.strftime("%Y-%m-%d")
    if re.fullmatch(r"DD/MM/YYYY", p):
        return d.strftime("%d/%m/%Y")
    if re.fullmatch(r"MM/YYYY|MM-YYYY", p):
        return d.strftime("%m/%Y" if "/" in p else "%m-%Y")
    if re.fullmatch(r"YYYY-MM", p):
        return d.strftime("%Y-%m")
    if re.fullmatch(r"M+/D+/Y+|MM-DD-YYYY", p) or "D" in p:
        return d.strftime("%m-%d-%Y" if "-" in p else "%m/%d/%Y")
    return d.strftime("%m/%d/%Y")


def looks_like_date_box(placeholder, label):
    return bool(re.fullmatch(r"\s*[MDY]{1,4}([/.-][MDY]{1,4}){1,2}\s*", str(placeholder or ""), re.I)
                or re.search(r"\b(mm|dd)\s*/\s*(dd|yyyy)\b", str(label or ""), re.I))


def option_for(part, d, options):
    """Option value for the month / day / year part of d among [(value, text)], or None."""
    want = {"year": [str(d.year)], "day": [str(d.day), f"{d.day:02d}"],
            "month": [str(d.month), f"{d.month:02d}", calendar.month_name[d.month].lower(),
                      calendar.month_abbr[d.month].lower()]}[part]
    for value, text in options:
        if str(text).strip().lower() in want or str(value).strip().lower() in want:
            return value
    return None


# One JS pass gives every visible empty date-ish control with its question text.
SCAN_JS = r"""(LABEL) => {
  const lab = new Function('return ' + LABEL)();
  const out = [];
  const near = el => { let n = el; for (let i = 0; i < 5 && n.parentElement; i++) { n = n.parentElement;
      if (n.querySelectorAll('input,select,textarea').length > 3) break; }
    const lg = el.closest('fieldset') && el.closest('fieldset').querySelector('legend');
    if (lg && lg.innerText.trim()) return lg.innerText.slice(0, 300);  // the group's own question
    return (n.innerText || '').slice(0, 300); };
  document.querySelectorAll('input,select').forEach((el, i) => {
    if (el.offsetParent === null || el.disabled) return;
    el.setAttribute('data-aa-date', i);
    const own = [el.name, el.id, el.getAttribute('aria-label') || '', el.getAttribute('placeholder') || ''].join(' ');
    let part = '';
    if (el.tagName === 'SELECT') {
      const first = el.options[0] ? el.options[0].text : '';
      const t = own + ' ' + first;
      part = /month|\bmm\b|\bmon\b/i.test(t) ? 'month' : /\bday\b|\bdd\b/i.test(t) ? 'day' : /year|\byyyy\b|\byy\b/i.test(t) ? 'year' : '';
      if (!part || el.selectedIndex > 0) return;
    } else if (!/^(date|month|text|tel)$/.test(el.type) || el.value) return;
    out.push({id: String(i), tag: el.tagName, type: el.type, part, placeholder: el.getAttribute('placeholder') || '',
              label: lab(el) || '', near: near(el),
              options: el.tagName === 'SELECT' ? [...el.options].map(o => [o.value, o.text]) : []});
  });
  return out;
}"""


def question_date(label, near, profile):
    """The label decides when it names a date we know (or one we must not fill, like date of birth);
    otherwise the text around the field (a fieldset legend, a heading) does."""
    if NOT_Q.search(str(label or "")):
        return None
    return wanted(label, profile) or wanted(near, profile)


def fill_dates(page, profile, label_js):
    """Fills the date fields this profile can answer. Returns how many it filled."""
    try:
        items = page.evaluate(SCAN_JS, label_js)
    except Exception:
        return 0
    n = 0
    for it in items:
        try:
            el = page.locator(f'[data-aa-date="{it["id"]}"]').first
            if it["tag"] == "SELECT":
                d = question_date(it["label"], it["near"], profile)
                v = option_for(it["part"], d, it["options"]) if d else None
                if v is not None:
                    el.select_option(value=v)
                    n += 1
                continue
            if it["type"] not in ("date", "month") and not looks_like_date_box(it["placeholder"], it["label"]):
                continue
            d = question_date(it["label"], "", profile) if it["label"].strip() else question_date("", it["near"][:120], profile)
            if not d:
                continue
            if it["type"] == "date":
                el.fill(d.strftime("%Y-%m-%d"))
            elif it["type"] == "month":
                el.fill(d.strftime("%Y-%m"))
            else:
                el.fill(formatted(d, it["placeholder"]))
                el.press("Escape")  # close a calendar popup the box may have opened
            n += 1
        except Exception:
            pass
    return n

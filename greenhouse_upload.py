"""T44: did a Greenhouse upload really register? Does not import paths.py.

The new Greenhouse job board (job-boards.greenhouse.io and .eu.) keeps the resume in its own form
state, not in the file input. Choosing a file asks Greenhouse's server for upload settings, sends the
file to storage, and only when that worked saves it in the form and shows the file name in place of
the buttons. A file sitting in the input proves nothing. It can fail three ways:
  - chosen before the page's scripts were running: the form never hears about it
  - chosen before the upload settings arrived: an error shows under the box
  - storage refused it: the progress bar never finishes
Registered = the file name block is there, with no progress bar and no "required" message.
"""
import re

# The upload widget around a file input, named by its heading's id ("upload-label-resume"), or null.
WIDGET_JS = """el => { const g = el.closest('.file-upload[role="group"]');
  return g && g.querySelector('.file-upload__wrapper') ? g.getAttribute('aria-labelledby') : null; }"""
ALL_WIDGETS_JS = """() => [...document.querySelectorAll('.file-upload[role="group"][aria-labelledby]')]
  .filter(g => g.querySelector('.file-upload__wrapper')).map(g => g.getAttribute('aria-labelledby'))"""
STATE_JS = """id => { const g = document.querySelector(`.file-upload[aria-labelledby="${CSS.escape(id)}"]`);
  if (!g) return null;
  const text = el => el ? (el.innerText || '').trim() : '';
  return {title: text(document.getElementById(id)).replace(/\\*$/, ''), file: text(g.querySelector('.file-upload__filename')),
          busy: !!g.querySelector('[role="progressbar"]'), has_input: !!g.querySelector('input[type="file"]'),
          error: text(g.querySelector('.helper-text--error'))}; }"""
REQUIRED = re.compile(r"\brequired\b", re.I)

MAX_SECONDS = 45  # a slow upload still shows its progress bar
IDLE_SECONDS = 8  # nothing happening at all: the page didn't notice the file


def widget_of(inp):
    try:
        return inp.evaluate(WIDGET_JS)
    except Exception:
        return None


def state(page, widget):
    try:
        return page.evaluate(STATE_JS, widget)
    except Exception:
        return None


def registered(s):
    return bool(s and s["file"] and not s["busy"] and not REQUIRED.search(s["error"]))


def wait_registered(page, widget):
    """The widget's last state: registered, failed with a message, stalled, or still busy at the limit."""
    s = None
    for tick in range(int(MAX_SECONDS * 2)):
        page.wait_for_timeout(500)
        s = state(page, widget)
        if registered(s):
            return s
        if s and not s["busy"] and (s["error"] or (not s["file"] and tick >= IDLE_SECONDS * 2)):
            return s
    return s


def send(page, inp, widget, path):
    """Chooses the file and waits for the form to take it, trying once more if the page wasn't ready.
    True if it registered."""
    inp.set_input_files(path)
    s = wait_registered(page, widget)
    if registered(s):
        return True
    if s and s["has_input"] and not s["busy"] and not s["file"]:  # the buttons are still there: safe to try again
        print("  the upload didn't register, trying once more")
        page.wait_for_timeout(5000)
        again = page.query_selector(f'.file-upload[aria-labelledby="{widget}"] input[type="file"]')
        if again:
            # choosing the same file again fires no change, so empty the input first. From JavaScript, which
            # fires nothing: an empty change event leaves Greenhouse's progress bar stuck
            again.evaluate("el => { el.value = ''; }")
            again.set_input_files(path)
            return registered(wait_registered(page, widget))
    return False


def problems(page, sent):
    """[message] for upload boxes that say "required", or that we filled and that don't hold the file now."""
    try:
        widgets = page.evaluate(ALL_WIDGETS_JS)
    except Exception:
        return []
    out = []
    for w in widgets:
        s = state(page, w)
        if not s or registered(s) or not (w in sent or REQUIRED.search(s["error"])):
            continue
        if s["busy"]:
            why = "the upload never finished"
        elif s["error"]:
            why = "the page says: " + " ".join(s["error"].split())[:150]
        else:
            why = "the form didn't take the file"
        out.append(f"{s['title'] or 'Upload'}: {why}")
    return out


# ---------- pausing ----------

ASKED = set()


def reset():
    ASKED.clear()


def ask(page, pause, sent):
    """One pause for each new upload problem. Returns what it asked about."""
    new = [p for p in problems(page, sent) if p not in ASKED]
    if not new:
        return []
    ASKED.update(new)
    pause(page, "An upload didn't register:\n"
          + "".join(f"      - {p}\n" for p in new)
          + "    Attach the file by hand in the browser (remove the old one first if a name shows) and check that\n"
            "    the 'required' message is gone. DON'T click Next or Submit, the script will go on.")
    return new


def warning(page, sent):
    """A line to put in front of the review-page message while an upload is still missing."""
    left = problems(page, sent)
    return ("WARNING, not attached: " + "; ".join(left) + "\n    ") if left else ""

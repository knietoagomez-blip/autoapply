"""The person submitted the application themselves while the run was paused. Does not import paths.py.

After every pause (workday.ask_human, and apply.py's Easy Apply prompt) after_pause() runs:
  - the web app's "I submitted it" button sends the word "submitted" instead of a bare Enter, or
  - a tab that is open now shows a confirmation page that wasn't there when this job started.
Either one raises SubmittedByHand, and apply.py marks the job submitted and goes on to the next one.

A wrong "yes" is the bad mistake (a job marked submitted is never applied to), a missed one costs a click
on the button. So a page with fields still to fill doesn't count unless BOTH its address and its words say
the application is in (a "next step" survey can sit under that). A page about an email address or an
account being confirmed never counts, nor does a confirmation that was already open before this job.
"""
import re
from urllib.parse import urlparse

ANSWER = "submitted"  # what the web app's button sends

# a whole part of the path: /confirmation, /thanks, /thank-you... never /thanksgiving-internship
URL_PATH = re.compile(r"/(confirmation|thanks|thank[-_]?you[a-z_-]*|thank)(?=[/.]|$)", re.I)
TEXT = re.compile(r"thank(s| you) for (applying|your application|submitting your application)|"
                  r"step one, done|"
                  r"\bapplication (has been |was )?(successfully )?(submitted|received)\b(?! (after|before|by|via|through|from)\b)|"
                  r"we(['’]ve| have) received your application|"
                  r"your application (has been |was )?(successfully )?(sent|submitted|received)", re.I)
# a confirmation of something else (the verification-link and account pauses lead to these)
NOT_AN_APPLICATION = re.compile(r"(e-?mail|account)( address)?( has been| is| was)?( successfully)? (verified|confirmed|activated|created)|"
                                r"(verify|confirm|activate) your (e-?mail|account)|"
                                r"thank(s| you) for (registering|signing up|subscribing|creating|verifying|confirming)|"
                                r"check your (e-?mail|inbox)", re.I)
# Visible boxes still waiting for an answer (not site search or newsletter sign-up).
OPEN_FIELDS_JS = r"""() => [...document.querySelectorAll('input,select,textarea')]
  .filter(e => e.getClientRects().length && !/^(hidden|search|submit|button|image|reset)$/.test(e.type)
          && !/search|keyword|^q$|query|newsletter|subscribe/i.test((e.name || '') + ' ' + (e.id || '') + ' ' + (e.placeholder || '')))
  .length"""
SKIP_HOSTS = re.compile(r"(^|\.)linkedin\.com$", re.I)
# application forms that sit in a frame; their confirmation shows inside it
FRAMES = re.compile(r"icims\.com|taleo\.net|successfactors\.|jobvite\.com|greenhouse\.io|myworkdayjobs\.com|smartrecruiters\.com|lever\.co", re.I)


class SubmittedByHand(BaseException):
    """Not an Exception on purpose: the form fillers catch Exception around nearly everything."""

    def __init__(self, how, text=""):
        super().__init__(how)
        self.how, self.text = how, text


_context, _before, _page, _ignore = None, set(), None, ()


def start_job(context, page=None, ignore=()):
    """Watch this browser for the next job. Confirmations already open now belong to something else.
    R20: with `page`, only that tab (and its frames) is watched, so a confirmation in another queued tab
    doesn't count for this one. `ignore`: tabs that belong to other jobs (the queue's tabs while a new job fills)."""
    global _context, _before, _page, _ignore
    _context, _page, _ignore = context, page, tuple(ignore)
    _before = {url for url, _ in confirmations(context, page, _ignore)}


def stop():
    global _context, _before, _page, _ignore
    _context, _before, _page, _ignore = None, set(), None, ()


def _is_confirmation(frame):
    """The page's text if this frame says an application was received, else None."""
    url = frame.evaluate("location.href")
    parts = urlparse(url)
    if parts.scheme not in ("http", "https", "file") or SKIP_HOSTS.search(parts.hostname or ""):
        return None
    text = " ".join((frame.evaluate("document.body ? document.body.innerText : ''") or "").split())[:4000]
    by_address, by_words = bool(URL_PATH.search(parts.path)), bool(TEXT.search(text))
    if not (by_address or by_words) or NOT_AN_APPLICATION.search(text):
        return None
    if not (by_address and by_words) and frame.evaluate(OPEN_FIELDS_JS):
        return None
    return text


def confirmations(context, page=None, ignore=()):
    """[(url, text)] for every open tab (or just `page`), and application frame in it, that shows a confirmation."""
    found = []
    try:
        pages = [page] if page is not None else [p for p in context.pages if not any(p is i for i in ignore)]
    except Exception:
        return found
    for page in pages:
        try:
            frames = [page.main_frame] + [f for f in page.frames if f != page.main_frame and FRAMES.search(f.url)]
        except Exception:
            continue
        for frame in frames:
            try:
                text = _is_confirmation(frame)
                if text is not None:
                    found.append((frame.evaluate("location.href"), text))
            except Exception:
                pass  # a tab that is closing or still loading
    return found


def _catch_up(context):
    """While input() waited, Playwright heard nothing. This lets it see new tabs and new addresses."""
    for page in list(context.pages):
        try:
            page.wait_for_timeout(700)
            return
        except Exception:
            pass


def after_pause(reply):
    """Call with what input() returned, every time a pause ends."""
    pressed = str(reply or "").strip().lower() == ANSWER
    found = []
    if _context is not None:
        try:
            _catch_up(_context)
            found = [(u, t) for u, t in confirmations(_context, _page, _ignore) if u not in _before]
        except Exception:
            pass
    if pressed:
        raise SubmittedByHand("button", found[0][1] if found else "")
    if found:
        print(f"  confirmation page found: {found[0][0].split('?')[0][:90]}")
        raise SubmittedByHand("confirmation page", found[0][1])

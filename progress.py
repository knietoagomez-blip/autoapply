"""R23: run progress lines for the web app's Live run strip.

`emit()` prints one `@@progress {...}` line, only when the web app started the run
(HANDSOFF_WEB=1). On the command line it prints nothing. It never raises.
`step_of()` reads "Step 2 of 5" style text (already taken from progress-like elements).
"""
import json
import os
import re

STAGES = ("opening", "signing_in", "filling", "review", "done", "queue")  # R20: "queue" = Filling k of N
MAX_TOTAL = 30

_STEP = re.compile(r"(?<![\d/.])(\d{1,2})\s*(?:of|/)\s*(\d{1,2})(?![\d/.])", re.I)


def emit(stage, page=None, total=None):
    try:
        if os.environ.get("HANDSOFF_WEB") != "1" or stage not in STAGES:
            return
        data = {"stage": stage}
        if isinstance(page, int) and not isinstance(page, bool) and page > 0:
            data["page"] = page
            if isinstance(total, int) and not isinstance(total, bool) and page <= total <= MAX_TOTAL:
                data["total"] = total
        print("@@progress " + json.dumps(data), flush=True)
    except Exception:
        pass


def step_of(text):
    """(page, total) from the first sane "N of M" / "N/M" in the text (a string or a list of strings),
    else (None, None). Page past the total, a zero, or a total over 30 is nonsense."""
    try:
        items = [text] if isinstance(text, str) else list(text or [])
        for t in items:
            for m in _STEP.finditer(str(t)):
                page, total = int(m.group(1)), int(m.group(2))
                if 1 <= page <= total <= MAX_TOTAL and total >= 2:
                    return page, total
    except Exception:
        pass
    return None, None

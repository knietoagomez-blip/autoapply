"""R6: LinkedIn pacing. Stdlib only. Does not import paths.py or playwright.

profile.yaml (all optional):
  linkedin_pacing: true           # false turns the gap, the cap and the night window off
  linkedin_daily_cap: 40          # LinkedIn job pages opened per local day, 0 = no cap
  linkedin_gap_seconds: [20, 60]  # random wait before each LinkedIn page, except the first of a run
  linkedin_night: "23:00-07:00"   # batch and retry runs do not open LinkedIn in this window, "" = none

R7 (optional, separate from linkedin_pacing, absent = off; they apply to every job site):
  quiet_hours: ""                 # e.g. "23:00-07:00": batch and retry runs start no new application then
  daily_application_cap: 0        # applications started per local day, 0 = no cap

Links the user passes by hand ("url" mode) only get a warning for the cap and the night window.
The day's count lives in the person's pacing.json. HANDSOFF_TEST_NO_PACING=1 makes gaps 0 (tests).
"""
import json
import os
import random
import re
import time
from collections import namedtuple

# night / quiet = (start_min, end_min, text) or None
Settings = namedtuple("Settings", "on cap gap night quiet app_cap", defaults=(None, 0))

DEFAULTS = {"linkedin_pacing": True, "linkedin_daily_cap": 40,
            "linkedin_gap_seconds": [20, 60], "linkedin_night": "23:00-07:00"}
_WINDOW = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _window(key, text):
    """(start_min, end_min, label) from "HH:MM-HH:MM", None for "". Bad text raises ValueError."""
    if not isinstance(text, str):
        raise ValueError(f"{key} must be a time window like \"23:00-07:00\" or \"\", not {text!r}.")
    if not text.strip():
        return None
    m = _WINDOW.match(text)
    if not m:
        raise ValueError(f"{key} must look like \"23:00-07:00\" (or \"\" for none), not {text!r}.")
    h1, m1, h2, m2 = (int(x) for x in m.groups())
    if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59:
        raise ValueError(f"{key} {text!r} has a time that does not exist.")
    return (h1 * 60 + m1, h2 * 60 + m2, f"{h1:02d}:{m1:02d} and {h2:02d}:{m2:02d}")


def settings(profile):
    """Validated Settings from a profile dict; bad values raise ValueError with a plain message."""
    p = profile or {}
    get = lambda k: p[k] if p.get(k) is not None else DEFAULTS[k]
    on = get("linkedin_pacing")
    if not isinstance(on, bool):
        raise ValueError(f"linkedin_pacing must be true or false, not {on!r}.")
    cap = get("linkedin_daily_cap")
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        raise ValueError(f"linkedin_daily_cap needs a whole number, 0 or more (0 = no cap), not {cap!r}.")
    gap = get("linkedin_gap_seconds")
    if not isinstance(gap, (list, tuple)) or len(gap) != 2 or not all(_num(x) and x >= 0 for x in gap):
        raise ValueError(f"linkedin_gap_seconds needs two numbers, 0 or more: [min, max], not {gap!r}.")
    if gap[0] > gap[1]:
        raise ValueError(f"linkedin_gap_seconds: min {gap[0]} is bigger than max {gap[1]}.")
    if gap[1] > 600:
        raise ValueError(f"linkedin_gap_seconds: max {gap[1]} is over 600 seconds.")
    night = _window("linkedin_night", p["linkedin_night"] if p.get("linkedin_night") is not None
                    else DEFAULTS["linkedin_night"])
    quiet = _window("quiet_hours", p["quiet_hours"] if p.get("quiet_hours") is not None else "")
    app_cap = p["daily_application_cap"] if p.get("daily_application_cap") is not None else 0
    if isinstance(app_cap, bool) or not isinstance(app_cap, int) or app_cap < 0:
        raise ValueError(f"daily_application_cap needs a whole number, 0 or more (0 = no cap), not {app_cap!r}.")
    return Settings(on, cap, (float(gap[0]), float(gap[1])), night, quiet, app_cap)


def in_night(night, minute):
    """True when minute-of-day falls in the window (start <= t < end, may cross midnight)."""
    if not night or night[0] == night[1]:
        return False
    s, e = night[0], night[1]
    return s <= minute < e if s < e else (minute >= s or minute < e)


class Pacer:
    def __init__(self, cfg, state_path, now=time.time, sleep=time.sleep, rng=None, local=time.localtime):
        self.cfg, self.path = cfg, state_path
        self.now, self.sleep, self.rng, self.local = now, sleep, rng or random.Random(), local
        self.opened = 0  # LinkedIn pages opened in this run

    def _today(self):
        return time.strftime("%Y-%m-%d", self.local(self.now()))

    def _counts(self, today):
        """(linkedin_opens, applications) for today. Old files without "applications" count 0."""
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("day") != today:
                return 0, 0
            out = []
            for k in ("linkedin_opens", "applications"):
                n = d.get(k, 0)
                if not isinstance(n, int) or isinstance(n, bool) or n < 0:
                    raise ValueError("bad count")
                out.append(n)
            return tuple(out)
        except FileNotFoundError:
            return 0, 0
        except Exception:
            print("  note: pacing.json could not be read, counting from 0 again")
            self._write(today, 0, 0)
            return 0, 0

    def _count(self, today):
        return self._counts(today)[0]

    def _write(self, today, n, apps=0):
        try:
            tmp = str(self.path) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"day": today, "linkedin_opens": n, "applications": apps}, f)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def before_application(self, mode):
        """R7: None = go ahead (the start is counted); a string = refused (batch / retry), with the reason.
        url mode (links the user passed) only warns. Both settings off = nothing read or written."""
        c = self.cfg
        if not c.quiet and not c.app_cap:
            return None
        today = self._today()
        opens, apps = self._counts(today)
        t = self.local(self.now())
        why = None
        if c.app_cap and apps >= c.app_cap:
            why = f"Daily application cap reached ({c.app_cap}) {today}"
        elif c.quiet and in_night(c.quiet, t.tm_hour * 60 + t.tm_min):
            why = f"Not starting new applications between {c.quiet[2]} (quiet_hours in profile.yaml)"
        if why:
            if mode in ("batch", "retry"):
                return why
            print(f"  note: {why}. Starting anyway because you passed this link yourself.")
        self._write(today, opens, apps + 1)
        return None

    def before_linkedin(self, mode):
        """None = go ahead (after any gap, and the open is counted); a string = refused, with the reason."""
        c = self.cfg
        if not c.on:
            return None
        today = self._today()
        n, apps = self._counts(today)
        t = self.local(self.now())
        why = None
        if c.cap and n >= c.cap:
            why = f"LinkedIn daily cap reached ({c.cap}) {today}"
        elif in_night(c.night, t.tm_hour * 60 + t.tm_min):
            why = f"LinkedIn is not opened between {c.night[2]} in batch runs"
        if why:
            if mode in ("batch", "retry"):
                return why
            print(f"  note: {why.replace(' in batch runs', '')}. Opening it anyway because you passed this link yourself.")
        if self.opened:
            lo, hi = c.gap
            secs = 0 if os.environ.get("HANDSOFF_TEST_NO_PACING") else self.rng.uniform(lo, hi)
            if secs > 0:
                print(f"  waiting {round(secs)} s before the next LinkedIn page (linkedin_pacing in profile.yaml)")
                self.sleep(secs)
        self.opened += 1
        self._write(today, n + 1, apps)
        return None

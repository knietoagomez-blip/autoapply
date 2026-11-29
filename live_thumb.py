"""R24: a small, recent picture of the browser page for Live run, for when the Chromium window is hidden.

Playwright's sync API only works on apply.py's main thread, and during a pause that thread sits in input().
So a snapshot is taken at moments our own code is running, and always right before a pause: while the run
waits for the person, the picture shows the page that needs them.

Files (in the person's folder, git-ignored, never in a report zip):
  live.jpg   JPEG of the visible part of the page, quality 50
  live.json  {"t": epoch, "url_host": host} or, while a password box is visible, {"hidden": "password", "t": epoch}
Never raises. Never blocks for more than about a second (screenshot timeout 3 s is a hard upper bound).
"""
import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse

JPG, TMP, INFO = "live.jpg", "live.jpg.tmp", "live.json"
MIN_GAP = 3.0  # seconds between throttled snapshots
SHOT_TIMEOUT_MS = 3000

_state = {"enabled": True, "last": 0.0}

PASSWORD_JS = """() => {
  for (const el of document.querySelectorAll('input[type=password]')) {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    if (r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none') return true;
  }
  return false;
}"""


def configure(enabled):
    """apply.py passes the profile's live_thumbnail key (default on)."""
    _state["enabled"] = enabled is not False and str(enabled).strip().lower() not in ("false", "no", "off", "0")
    _state["last"] = 0.0


def _real_page(page):
    """generic.FramePage keeps the real tab as _page; screenshots must come from it."""
    inner = getattr(page, "__dict__", {}).get("_page")
    return inner if inner is not None else page


def _remove(folder, *names):
    for n in names:
        try:
            (Path(folder) / n).unlink()
        except OSError:
            pass


def _write_info(folder, data):
    f = Path(folder) / INFO
    tmp = Path(folder) / (INFO + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, f)


def _password_visible(page):
    try:
        frames = list(page.frames)
    except Exception:
        frames = [page.main_frame]
    for fr in frames:
        try:
            if fr.evaluate(PASSWORD_JS):
                return True
        except Exception:
            continue
    return False


def snap(page, folder, force=False):
    """Write the picture (or the password placeholder). force skips the 3 s throttle."""
    try:
        if not _state["enabled"]:
            return
        now = time.time()
        if not force and now - _state["last"] < MIN_GAP:
            return
        _state["last"] = now
        page = _real_page(page)
        folder = Path(folder)
        if _password_visible(page):
            _remove(folder, JPG, TMP)
            _write_info(folder, {"hidden": "password", "t": now})
            return
        tmp = folder / TMP
        page.screenshot(path=str(tmp), type="jpeg", quality=50, full_page=False, timeout=SHOT_TIMEOUT_MS)
        os.replace(tmp, folder / JPG)
        try:
            host = urlparse(page.url).hostname or ""
        except Exception:
            host = ""
        _write_info(folder, {"t": now, "url_host": host})
    except Exception:
        try:
            _remove(folder, TMP)
        except Exception:
            pass


def clear(folder):
    _remove(folder, JPG, TMP, INFO, INFO + ".tmp")


# ---------- web route ----------

def handle_get(web, name, args):
    """GET /api/live-thumb?person=NAME           the JPEG (404 unless this person has a run and a picture)
       GET /api/live-thumb?person=NAME&info=1    {"run": bool, "t":..., "url_host":... | "hidden": "password"}"""
    import webext
    web.folder(name)  # unknown person -> error from web.folder
    running = bool(web.active(name))
    folder = Path(web.folder(name))
    if (args.get("info") or [""])[0]:
        out = {"run": running}
        if running:
            try:
                out.update(json.loads((folder / INFO).read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        return out
    if not running:
        raise KeyError("No run")
    try:
        data = (folder / JPG).read_bytes()
    except OSError:
        raise KeyError("No picture") from None
    return webext.Raw(data, "image/jpeg", {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

"""Keeps HandsOff up to date, so nobody has to run `git pull`.

web.py calls update() each time HandsOff starts (HandsOff.app, start.command and start.bat all
start web.py). It gets the newest main from GitHub and moves this copy forward to it, but only
when that can't touch anything on this computer:
  - this folder is its own git copy, on the main branch,
  - none of HandsOff's own files were changed here (profiles/, trackers, secrets are never
    part of git, so they never block an update and are never touched),
  - this copy has no saved changes of its own that main doesn't have (fast-forward only).
Otherwise it leaves everything as it is and says why in plain words. No internet = start anyway.
If requirements.txt changed, it reinstalls the packages; if that fails, it goes back to the
version that was there, so HandsOff still starts.

  python updater.py           # update now (what web.py does at start)
  python updater.py --check   # only say whether an update is waiting

HANDSOFF_NO_UPDATE=1 turns it off (for working on HandsOff itself). Stdlib only, on purpose:
it has to work even when a package is missing.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BRANCH = "main"
REMOTE_REF = f"refs/remotes/origin/{BRANCH}"
FETCH_SECONDS = 25

# Plain-English messages. Shown in Terminal and on a banner in the web app.
MSG = {
    "updated": "HandsOff updated itself to the newest version.",
    "updated_pkgs": "HandsOff updated itself to the newest version and installed what it needs.",
    "current": "HandsOff is up to date.",
    "offline": "HandsOff couldn't check for updates (no internet?), so it's starting the version you have.",
    "no_access": ("HandsOff couldn't check for updates because GitHub wants a sign-in first, so it's starting "
                  "the version you have. Ask whoever set up HandsOff for you to sign this computer in to GitHub."),
    "branch": ("HandsOff didn't update itself because this copy is set to a test version ({b}), "
               "not the main one. Nothing was changed."),
    "dirty": ("HandsOff didn't update itself because some of its own files were changed on this "
              "computer ({files}). Nothing was changed, and your profiles and tracker are fine. "
              "Ask whoever set up HandsOff for you to take a look."),
    "ahead": ("HandsOff didn't update itself because this copy has changes saved on this computer "
              "that the main version doesn't have. Nothing was changed."),
    "failed": "HandsOff couldn't update itself this time, so it's starting the version you have.",
    "pkgs_failed": ("A new version of HandsOff was ready, but the extra pieces it needs wouldn't install "
                    "(no internet?), so HandsOff kept the version you had. It will try again next time."),
    "no_venv": ("A new version of HandsOff was ready, but it needs new packages and HandsOff isn't "
                "running from its venv, so it kept the version you had. Start it with start.command "
                "(Windows: start.bat) and it will finish the update."),
    "available": "A new version of HandsOff is ready.",
}


def _env():
    # never ask for a password or open an editor; fail instead
    return dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="", SSH_ASKPASS="", GIT_EDITOR="true",
                LC_ALL="C", LANG="C")


def git(*args, timeout=30):
    """(ok, output) for one git command in this folder. Missing git or a hang = not ok."""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                           timeout=timeout, env=_env(), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stdout if r.returncode == 0 else (r.stderr or r.stdout)).strip()


def result(state, message=None, **kw):
    return {"state": state, "message": message if message is not None else MSG.get(state), **kw}


def _own_repo():
    """True when ROOT is the top of its own git copy (never a parent folder's repo)."""
    ok, top = git("rev-parse", "--show-toplevel")
    if not ok:
        return False
    try:
        return Path(top).resolve() == ROOT
    except OSError:
        return False


def _local_problem():
    """A result saying why updating isn't safe here, or None when it is."""
    if os.environ.get("HANDSOFF_NO_UPDATE"):
        return result("off", None)
    if not _own_repo():
        return result("off", "HandsOff can't update itself because this folder wasn't set up with git.")
    ok, branch = git("symbolic-ref", "--short", "-q", "HEAD")
    if not ok or not branch:
        return result("branch", MSG["branch"].format(b="a fixed version"))
    if branch != BRANCH:
        return result("branch", MSG["branch"].format(b=f'"{branch}"'))
    git("update-index", "-q", "--refresh")  # a file touched but not changed doesn't count
    ok, out = git("diff", "--name-only", "HEAD")  # changed tracked files, saved for commit or not
    if not ok:
        return result("failed", detail=out)
    if out:
        files = [f for f in out.splitlines() if f.strip()]
        shown = ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
        return result("dirty", MSG["dirty"].format(files=shown), files=files)
    return None


def _fetch():
    ok, out = git("fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{BRANCH}:{REMOTE_REF}",
                  timeout=FETCH_SECONDS)
    return ok, out


def _counts():
    """(behind, ahead) of HEAD against origin/main, or None."""
    ok, out = git("rev-list", "--left-right", "--count", f"{REMOTE_REF}...HEAD")
    if not ok:
        return None
    try:
        behind, ahead = (int(x) for x in out.split())
    except ValueError:
        return None
    return behind, ahead


def check(fetch=True):
    """Is an update waiting? Changes nothing on disk except git's copy of origin/main."""
    problem = _local_problem()
    if problem:
        return problem
    if fetch:
        ok, out = _fetch()
        if not ok:
            denied = re.search(r"authentication|could not read username|permission denied|repository not found"
                               r"|terminal prompts disabled|403", out, re.I)
            return result("no_access" if denied else "offline", detail=out)
    c = _counts()
    if c is None:
        return result("failed")
    behind, ahead = c
    if ahead:
        return result("ahead")
    if behind:
        return result("available", behind=behind)
    return result("current")


def in_venv():
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix) or bool(os.environ.get("VIRTUAL_ENV"))


def _install(old, new, python):
    """Reinstall packages when requirements.txt changed between old and new. (ok, changed)."""
    ok, _ = git("diff", "--quiet", old, new, "--", "requirements.txt")
    if ok:  # exit 0 = no difference
        return True, False
    if not in_venv():
        return None, True
    print("HandsOff: installing what the new version needs (this can take a minute)...", flush=True)
    try:
        r = subprocess.run([python, "-m", "pip", "install", "--disable-pip-version-check", "-q",
                            "-r", str(ROOT / "requirements.txt")], cwd=ROOT, timeout=900)
        if r.returncode != 0:
            return False, True
        _, diff = git("diff", old, new, "--", "requirements.txt")
        if "playwright" in diff.lower():  # a new Playwright wants its matching browser
            subprocess.run([python, "-m", "playwright", "install", "chromium"], cwd=ROOT, timeout=900)
    except (OSError, subprocess.TimeoutExpired):
        return False, True
    return True, True


def update(python=None):
    """Move to the newest main if that's safe. Returns a result dict; 'updated' means the code changed
    and the caller should restart itself to run it."""
    python = python or sys.executable
    first = check(fetch=True)
    if first["state"] != "available":
        return first
    ok, old = git("rev-parse", "HEAD")
    if not ok:
        return result("failed", detail=old)
    ok, out = git("merge", "--ff-only", "--quiet", REMOTE_REF)
    if not ok:  # e.g. a new file would land on an untracked one: git refuses, nothing changes
        return result("failed", detail=out)
    _, new = git("rev-parse", "HEAD")
    done, changed = _install(old, new, python)
    if done is not True:
        # go back to the version that worked; --keep refuses rather than lose anything
        git("reset", "--quiet", "--keep", old)
        return result("no_venv" if done is None else "pkgs_failed")
    return result("updated_pkgs" if changed else "updated", behind=first.get("behind"), old=old, new=new)


def main(argv):
    r = check() if "--check" in argv else update()
    if r.get("message"):
        print("HandsOff:", r["message"])
    if r.get("detail") and r["state"] in ("failed", "offline", "no_access"):
        print("  (git said:", r["detail"].splitlines()[-1] + ")")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

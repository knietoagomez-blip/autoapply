"""Keeps HandsOff up to date, so nobody has to run `git pull`.

web.py calls update() each time HandsOff starts (HandsOff.app, start.command and start.bat all
start web.py). It gets the newest main from GitHub and moves this copy forward to it, but only
when that can't touch anything on this computer:
  - this folder is its own git copy,
  - none of HandsOff's own files were changed here (profiles/, trackers, secrets are never
    part of git, so they never block an update and are never touched),
  - this copy has no saved changes of its own that main doesn't have (fast-forward only).
A copy left on a test branch is moved back to main by itself, as long as that loses nothing:
no changed files, and the branch has no saved changes of its own that main doesn't have (it
stays on the computer either way). Otherwise it leaves everything as it is and says why in plain words. No internet = start anyway.
If requirements.txt changed, it reinstalls the packages; if that fails, it goes back to the
version that was there, so HandsOff still starts.

  python updater.py           # update now (what web.py does at start)
  python updater.py --check   # only say whether an update is waiting

HANDSOFF_NO_UPDATE=1 turns it off (for working on HandsOff itself). To keep updating main but never
leave a test branch, create an empty file named .stay-on-branch in this folder (or set
HANDSOFF_STAY_ON_BRANCH=1). Stdlib only, on purpose:
it has to work even when a package is missing.
"""
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BRANCH = "main"
REMOTE_REF = f"refs/remotes/origin/{BRANCH}"
FETCH_SECONDS = 25
STAY_FILE = ".stay-on-branch"  # in ROOT: never move this copy off its test branch (developers)

# Plain-English messages. Shown in Terminal and on a banner in the web app.
MSG = {
    "updated": "HandsOff updated itself to the newest version.",
    "updated_pkgs": "HandsOff updated itself to the newest version and installed what it needs.",
    "current": "HandsOff is up to date.",
    "offline": "HandsOff couldn't check for updates (no internet?), so it's starting the version you have.",
    "no_access": ("HandsOff couldn't check for updates because GitHub wants a sign-in first, so it's starting "
                  "the version you have. Ask whoever set up HandsOff for you to sign this computer in to GitHub."),
    "branch": ("HandsOff didn't update itself because this copy is set to stay on a test version ({b}). "
               "Nothing was changed. To get the main version again, delete the file .stay-on-branch "
               "in the HandsOff folder."),
    "branch_ahead": ("HandsOff didn't update itself because this copy is on a test version ({b}) that has "
                     "changes the main version doesn't have yet. Nothing was changed. Ask whoever set up "
                     "HandsOff for you whether it's OK to go back to the main version."),
    "switched": ("HandsOff moved this copy from a test version ({b}) back to the main one and updated it "
                 "to the newest version."),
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


def _branch():
    """The branch this copy is on, or None for a fixed version (detached HEAD)."""
    ok, branch = git("symbolic-ref", "--short", "-q", "HEAD")
    return branch if ok and branch else None


def _name(branch):
    return f'"{branch}"' if branch else "a fixed version"


def _stay_on_branch():
    return bool(os.environ.get("HANDSOFF_STAY_ON_BRANCH")) or (ROOT / STAY_FILE).exists()


def _count(rng):
    """How many commits are in rng (e.g. 'A..B'), or None."""
    ok, out = git("rev-list", "--count", rng)
    try:
        return int(out) if ok else None
    except ValueError:
        return None


def _local_problem():
    """A result saying why updating isn't safe here, or None when it is."""
    # Packaged builds are refreshed by the HandsOff launcher from GitHub beta releases.
    # The replaceable source tree deliberately has no .git directory.
    if os.environ.get("HANDSOFF_RELEASE_MODE") == "1":
        return result("off", None)
    if os.environ.get("HANDSOFF_NO_UPDATE"):
        return result("off", None)
    if not _own_repo():
        return result("off", "HandsOff can't update itself because this folder wasn't set up with git.")
    branch = _branch()
    if branch != BRANCH and _stay_on_branch():
        return result("branch", MSG["branch"].format(b=_name(branch)))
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


def _release_mode():
    return os.environ.get("HANDSOFF_RELEASE_MODE") == "1"


def release_check(timeout=10):
    """R3: in the packaged Mac beta, is a newer signed beta published? Reads one small checksum
    file and changes nothing. Downloading and installing is bootstrap.sh's job (a restart)."""
    mine = (os.environ.get("HANDSOFF_VERSION") or "").strip().lower()
    base = (os.environ.get("HANDSOFF_RELEASE_URL") or "").strip().rstrip("/")
    if not mine or not base:
        return result("off", None)
    url = f"{base}/handsoff-source.sha256?fresh={int(time.time())}"
    try:
        with urllib.request.urlopen(url, timeout=timeout, context=ssl.create_default_context()) as r:
            text = r.read(4096).decode("utf-8", "replace")
    except (OSError, ValueError, urllib.error.URLError, ssl.SSLError) as e:  # URLError, timeouts, bad URL
        return result("offline", detail=str(e))
    words = text.split()
    remote = words[0].lower() if words else ""
    if not re.fullmatch(r"[0-9a-f]{64}", remote):
        return result("failed", detail="the release checksum file is unreadable")
    if remote == mine:
        return result("current")
    skip = ""
    support = os.environ.get("HANDSOFF_SUPPORT_DIR")
    if support:
        try:
            skip = (Path(support) / "skip-version").read_text().strip().lower()
        except OSError:
            skip = ""
    if skip and remote == skip:  # that version failed to start here before: don't offer it again
        return result("current")
    return result("available", version=remote)


def check(fetch=True):
    """Is an update waiting? Changes nothing on disk except git's copy of origin/main."""
    if _release_mode():
        return release_check()
    problem = _local_problem()
    if problem:
        return problem
    if fetch:
        ok, out = _fetch()
        if not ok:
            denied = re.search(r"authentication|could not read username|permission denied|repository not found"
                               r"|terminal prompts disabled|403", out, re.I)
            return result("no_access" if denied else "offline", detail=out)
    branch = _branch()
    if branch != BRANCH:  # a test branch: move to main only when nothing would be left behind
        extra = _count(f"{REMOTE_REF}..HEAD")
        if extra is None:
            return result("failed")
        if extra:
            return result("branch_ahead", MSG["branch_ahead"].format(b=_name(branch)), branch=branch)
        ok, _ = git("rev-parse", "--verify", "-q", f"refs/heads/{BRANCH}")
        if ok and _count(f"{REMOTE_REF}..refs/heads/{BRANCH}"):
            return result("ahead")  # this computer's own main has commits GitHub's doesn't
        return result("available", behind=_count(f"HEAD..{REMOTE_REF}"), switch=_name(branch))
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
    if _release_mode():  # start-up updates are bootstrap.sh's job
        return result("off", None)
    first = check(fetch=True)
    if first["state"] != "available":
        return first
    ok, old = git("rev-parse", "HEAD")
    if not ok:
        return result("failed", detail=old)
    switch = first.get("switch")
    if switch:
        old_branch = _branch()
        had_main, old_main = git("rev-parse", "--verify", "-q", f"refs/heads/{BRANCH}")
        # main = GitHub's main (local main was checked to have nothing extra), then go to it.
        # checkout refuses, changing nothing, if an untracked file is in the way.
        ok, out = git("checkout", "--quiet", "-B", BRANCH, "--track", REMOTE_REF)
    else:
        ok, out = git("merge", "--ff-only", "--quiet", REMOTE_REF)
    if not ok:  # e.g. a new file would land on an untracked one: git refuses, nothing changes
        return result("failed", detail=out)
    _, new = git("rev-parse", "HEAD")
    done, changed = _install(old, new, python)
    if done is not True:
        # go back to the version that worked; --keep refuses rather than lose anything
        if switch:
            git("checkout", "--quiet", old_branch or old)
            if had_main:
                git("branch", "--quiet", "-f", BRANCH, old_main)
            else:
                git("branch", "--quiet", "-D", BRANCH)
        else:
            git("reset", "--quiet", "--keep", old)
        return result("no_venv" if done is None else "pkgs_failed")
    state = "updated_pkgs" if changed else "updated"
    msg = None
    if switch:
        msg = MSG["switched"].format(b=switch) + (" It also installed what it needs." if changed else "")
    return result(state, msg, behind=first.get("behind"), old=old, new=new, switched=switch)


def main(argv):
    r = check() if "--check" in argv else update()
    if r.get("message"):
        print("HandsOff:", r["message"])
    if r.get("detail") and r["state"] in ("failed", "offline", "no_access"):
        print("  (git said:", r["detail"].splitlines()[-1] + ")")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

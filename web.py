"""Local web app for HandsOff.

  python web.py              # opens http://127.0.0.1:8765 in your browser
  python web.py --port 9000  # another port
  python web.py --no-open    # don't open the browser

It only listens on this computer (127.0.0.1). It runs the same scripts as the terminal
(find_jobs.py, apply.py) and shows their output live. When a script stops and waits
for Enter (CAPTCHA, review page, missing answers), the page shows a "needs you" card
and its button sends the Enter. It never passes --auto-submit.
"""
import argparse
import base64
import json
import os
import socketserver
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import profile_layout

ROOT = Path(__file__).resolve().parent
# Same rule as paths.py, kept here because web.py must not import paths.py (it picks one person
# at import, and a copy of web.py elsewhere would read that copy's paths.py folder).
DATA_ROOT = Path(os.environ.get("HANDSOFF_DATA_DIR", ROOT)).expanduser().resolve()
PROFILES = DATA_ROOT / "profiles"
if __name__ == "__main__":
    profile_layout.require_profiles(DATA_ROOT, allow_empty=True)

import yaml

import answers
import filled
import resume_pick
import approval
import history
import csvstore
import importer
import job_labels
import updater
import webext
from csvstore import load_rows, save_rows

PAGE = ROOT / "webapp" / "index.html"
FAVICON = ROOT / "webapp" / "favicon.png"
STATIC = {  # fixed list of files the page loads, all local so the app works offline
    "/fonts/montserrat-800.woff2": (ROOT / "webapp" / "fonts" / "montserrat-800.woff2", "font/woff2"),  # wordmark
}
APP_DIR = ROOT / "webapp" / "app"  # feature scripts and styles, one pair per feature (see webext.py)
APP_FILE = re.compile(r"^/app/([a-z0-9-]+\.(?:js|css))$")
APP_TYPES = {"js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8"}
ROOT_NAME = "_root"  # stands for the old single-person layout (files in the repo root)
STATUSES = list(csvstore.BASE_STATUSES)  # the one list lives in csvstore.py
GATED_STATUSES = list(csvstore.GATED_STATUSES)  # only used when require_approval is on


def offered(gated):
    """Statuses a row may be set to / counted under for this person."""
    return STATUSES + (GATED_STATUSES if gated else [])
SECRET_KEYS = ["EMAIL_APP_PASSWORD", "EMAIL_ADDRESS", "EMAIL_IMAP_HOST", "WORKDAY_PASSWORD", "ICIMS_PASSWORD",
               "APIFY_TOKEN", "FIRECRAWL_API_KEY", "ANTHROPIC_API_KEY"]
TOKEN = secrets.token_urlsafe(24)  # the page gets it; other websites can't, so they can't drive the app
COLS = csvstore.COLS  # tracker.py isn't imported here: its paths.py would pick one person for the whole server


# ---------- people and their files ----------

def people():
    names = profile_layout.profiles(DATA_ROOT)
    if names:
        return names
    if profile_layout.legacy_allowed() and profile_layout.root_layout_present(DATA_ROOT):
        return [ROOT_NAME]
    return []


def folder(name):
    if name == ROOT_NAME:
        if not profile_layout.legacy_allowed():
            raise KeyError("The old root profile layout is no longer supported. Run `python migrate.py --name NAME`.")
        return DATA_ROOT
    if name not in people():
        raise KeyError(f"No profile '{name}'")
    return PROFILES / name


def profile_args(name):
    if name == ROOT_NAME:
        if not profile_layout.legacy_allowed():
            raise KeyError("The old root profile layout is no longer supported. Run `python migrate.py --name NAME`.")
        return []
    return ["--profile", name]


def read_secret_names(name):
    """Which keys are set (never their values). Personal keys come only from the person's file."""
    if name == ROOT_NAME and not profile_layout.legacy_allowed():
        raise KeyError("The old root profile layout is no longer supported. Run `python migrate.py --name NAME`.")
    have = {}
    files = [DATA_ROOT / "secrets.env"] if name == ROOT_NAME else [DATA_ROOT / "secrets.env", folder(name) / "secrets.env"]
    personal = {"EMAIL_APP_PASSWORD", "EMAIL_ADDRESS", "EMAIL_IMAP_HOST", "WORKDAY_PASSWORD", "ICIMS_PASSWORD"}
    for i, f in enumerate(files):
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            if name != ROOT_NAME and i == 0 and k in personal:
                continue
            if v.strip().strip("'\""):
                have[k] = True
    if name != ROOT_NAME:  # R12: personal keys kept in the keychain (names only, never values)
        import secret_store
        for k in secret_store.names(name):
            have[k] = True
    for k in ("APIFY_TOKEN", "FIRECRAWL_API_KEY", "ANTHROPIC_API_KEY"):
        if os.environ.get(k):
            have[k] = True
    return {k: bool(have.get(k)) for k in SECRET_KEYS}


def resolve_file(name, p):
    if not p:
        return None
    p = Path(os.path.expanduser(str(p)))
    if p.is_absolute():
        return p
    for base in (folder(name), ROOT):
        if (base / p).exists():
            return base / p
    return folder(name) / p


def profile_first(prof):
    try:
        return answers.enabled(prof if isinstance(prof, dict) else {})
    except ValueError:
        return False


def profile_info(name):
    f = folder(name) / "profile.yaml"
    raw = f.read_text(encoding="utf-8") if f.exists() else ""
    try:
        prof = yaml.safe_load(raw) or {}
        err = None
    except yaml.YAMLError as e:
        prof, err = {}, str(e)
    files = {}
    for k in ("resume_path", "transcript_path", "cover_letter_path"):
        p = resolve_file(name, prof.get(k))
        files[k] = {"name": prof.get(k) or "", "exists": bool(p and p.exists())}
    basics = {k: prof.get(k, "") for k in ("first_name", "last_name", "email", "phone", "address1", "city",
                                            "postal_code", "country", "school", "school_start", "major", "degree",
                                            "degree_full", "grad_year", "gpa", "state", "linkedin_url", "accept_terms")}
    return {"raw": raw, "error": err, "basics": basics, "files": files, "greetings": greetings(prof),
            "answers": prof.get("answers") or [], "text_answers": prof.get("text_answers") or [],
            "essayCount": len(prof.get("essays") or []) if isinstance(prof.get("essays"), list) else 0,
            "secrets": read_secret_names(name), **({"profileFirst": True} if profile_first(prof) else {})}


def greetings(prof):
    """Optional `greeting:` in profile.yaml (a line or a list): extra Overview headlines for that person only."""
    g = prof.get("greeting")
    lines = [g] if isinstance(g, str) else g if isinstance(g, list) else []
    return [str(x).strip()[:120] for x in lines if isinstance(x, (str, int, float)) and str(x).strip()][:5]


def save_profile(name, raw):
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        raise ValueError(f"Not saved. The YAML has a mistake: {e}")
    if not isinstance(data, dict):
        raise ValueError("Not saved. profile.yaml must be a list of key: value lines.")
    try:
        approval.required(data)
        answers.enabled(data)
        answers.guard_settings(data)
        filled.outline_setting(data)
        resume_pick.settings(data)
    except ValueError as e:
        raise ValueError(f"Not saved. {e}")
    for key in ("answers", "text_answers", "checkbox_answers"):
        for i, r in enumerate(data.get(key) or []):
            if not isinstance(r, dict) or "match" not in r or "answer" not in r:
                raise ValueError(f"Not saved. {key} item {i + 1} needs both match: and answer:.")
            try:
                re.compile(str(r["match"]))
            except re.error as e:
                raise ValueError(f"Not saved. {key} item {i + 1} has a broken pattern: {e}")
    f = folder(name) / "profile.yaml"
    if f.exists():
        shutil.copy2(f, f.with_name("profile.yaml.bak"))
    f.write_text(raw, encoding="utf-8")


def save_profile_basics(name, values):
    fields = ("first_name", "last_name", "email", "phone", "address1", "city", "state", "postal_code", "country",
              "school", "school_start", "major", "degree", "degree_full", "grad_year", "gpa", "linkedin_url")
    prof_file = folder(name) / "profile.yaml"
    try:
        current = yaml.safe_load(prof_file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"The profile file has a YAML mistake. Use Edit file to repair it first: {e}")
    if not isinstance(current, dict):
        raise ValueError("Profile file is not a valid set of fields. Use Edit file to repair it.")
    changes = {}
    for key in fields:
        value = str(values.get(key, "")).strip()
        if len(value) > 300 or "\n" in value or "\r" in value:
            raise ValueError(f"Check {key.replace('_', ' ')} and try again.")
        changes[key] = value
    changes["accept_terms"] = bool(values.get("accept_terms"))
    if "grad_month" in values:  # M6: only when sent, so other saves never blank it
        gm = str(values.get("grad_month") or "").strip()
        if len(gm) > 20 or "\n" in gm:
            raise ValueError("Check grad month and try again.")
        changes["grad_month"] = gm
    lines = prof_file.read_text(encoding="utf-8").splitlines()
    for key, value in changes.items():
        pattern = re.compile(r"^\s*#?\s*" + re.escape(key) + r"\s*:")
        replacement = f"{key}: {json.dumps(value, ensure_ascii=False)}" if isinstance(value, str) else f"{key}: {'true' if value else 'false'}"
        for i, line in enumerate(lines):
            if pattern.match(line):
                lines[i] = replacement
                break
        else:
            lines.append(replacement)
    prof_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(prof_file, 0o600)
    return profile_info(name)


def create_profile(name):
    """Create a private, blank applicant profile without needing the command line."""
    name = str(name or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,30}", name) or name == "all":
        raise ValueError("Choose a short name using letters, numbers, hyphens or underscores.")
    dest = PROFILES / name
    if (dest / "profile.yaml").exists():
        raise ValueError("That profile already exists.")
    dest.mkdir(parents=True, exist_ok=True)
    os.chmod(dest, 0o700)
    template = (ROOT / "profile.example.yaml").read_text(encoding="utf-8")
    template = template.replace('first_name: ""', f'first_name: "{name.title()}"', 1)
    template = template.replace("accept_terms: true", "accept_terms: false", 1)
    (dest / "profile.yaml").write_text(template, encoding="utf-8")
    from new_profile import SECRETS_TEMPLATE
    secret_file = dest / "secrets.env"
    secret_file.write_text(SECRETS_TEMPLATE, encoding="utf-8")
    os.chmod(secret_file, 0o600)
    return name


def upload_profile_file(name, field, encoded):
    fields = {"resume": "resume_path", "transcript": "transcript_path", "cover_letter": "cover_letter_path"}
    if field not in fields:
        raise ValueError("Unknown profile file.")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        raise ValueError("That file could not be read. Choose it again and retry.")
    if not content or len(content) > 20 * 1024 * 1024:
        raise ValueError("Choose a PDF smaller than 20 MB.")
    if not content.startswith(b"%PDF-"):
        raise ValueError("Choose a PDF file.")
    dest = folder(name)
    filename = {"resume": "resume.pdf", "transcript": "transcript.pdf",
                "cover_letter": "cover-letter.pdf"}[field]
    target = dest / filename
    target.write_bytes(content)
    os.chmod(target, 0o600)
    prof = dest / "profile.yaml"
    lines = prof.read_text(encoding="utf-8").splitlines()
    key = fields[field]
    pattern = re.compile(r"^\s*#?\s*" + re.escape(key) + r"\s*:")
    for i, line in enumerate(lines):
        if pattern.match(line):
            lines[i] = f'{key}: "{filename}"'
            break
    else:
        lines.append(f'{key}: "{filename}"')
    prof.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return profile_info(name)


def save_secret(name, key, value):
    if name == ROOT_NAME and not profile_layout.legacy_allowed():
        raise KeyError("The old root profile layout is no longer supported. Run `python migrate.py --name NAME`.")
    allowed = set(SECRET_KEYS)
    if key not in allowed:
        raise ValueError("Unknown setting.")
    value = str(value or "")
    if "\n" in value or "\r" in value:
        raise ValueError("Enter one line of text.")
    personal = {"EMAIL_APP_PASSWORD", "EMAIL_ADDRESS", "EMAIL_IMAP_HOST", "WORKDAY_PASSWORD", "ICIMS_PASSWORD"}
    target = (folder(name) / "secrets.env") if name != ROOT_NAME and key in personal else DATA_ROOT / "secrets.env"
    if name != ROOT_NAME and key in personal:  # R12: the keychain when there is one; the plain line goes
        import secret_store
        if secret_store.available():
            if value and not secret_store.set(name, key, value):
                pass  # keychain refused it: keep it in secrets.env as before
            else:
                if not value:
                    secret_store.delete(name, key)
                secret_store.drop_lines(target, [key])
                return {key: bool(value)}
    target.parent.mkdir(parents=True, exist_ok=True)
    old = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    kept = [line for line in old if line.split("=", 1)[0].strip().removeprefix("export ").strip() != key]
    if value:
        kept.append(f"{key}={value}")
    target.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    os.chmod(target, 0o600)
    return {key: bool(value)}


def test_question(name, question):
    """Ask the real rules (built-in + profile.yaml) which answer a question gets, in a child process
    so paths.py picks the right person."""
    code = ("import json,re,sys,paths,answers;from workday import rules_for;"
            "p=paths.ACTIVE.load_profile();rs=answers.guard(rules_for(p),p);n=len(rs)-len(p.get('answers') or []);"
            "q=sys.stdin.read();out=None\n"
            "if isinstance(rs,answers.Classic):\n"
            " r=answers.find(q,rs)\n"
            " if r is not None:\n"
            "  i=next(k for k,x in enumerate(rs) if x is r)\n"
            "  out={'answer':str(r['answer']),'match':r['match'],'builtin':i<n,'index':i-n if i>=n else i}\n"
            " elif answers.needs_person(q,rs): out={'pauses':True}\n"
            " print(json.dumps(out));sys.exit()\n"
            "if isinstance(rs,answers.ProfileFirst):\n"
            " r=answers.find(q,rs);own=[x for x in rs if x['source']=='profile']\n"
            " if r: out={'answer':str(r['answer']),'match':r['match'],'builtin':r['source']!='profile',"
            "'source':r['source'],'index':own.index(r) if r['source']=='profile' else -1}\n"
            " elif answers.needs_person(q,rs): out={'pauses':True}\n"
            " print(json.dumps(out));sys.exit()\n"
            "for i,r in enumerate(rs):\n"
            " if re.search(r['match'],q,re.I|re.M):\n"
            "  out={'answer':str(r['answer']),'match':r['match'],'builtin':i<n,'index':i-n if i>=n else i};break\n"
            "print(json.dumps(out))")
    r = subprocess.run([sys.executable, "-c", code] + profile_args(name), input=question, capture_output=True,
                       text=True, cwd=ROOT, timeout=30)
    if r.returncode != 0:
        raise ValueError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout) else "test failed")
    return json.loads(r.stdout.strip().splitlines()[-1])


# ---------- runs ----------

PROMPT_END = re.compile(r"(press enter[^\n]*|\[y\]es / \[s\]kip / \[q\]uit:\s*)$", re.I)


def pause_kind(msg):
    m = msg.lower()
    if "captcha" in m:
        return "captcha"
    if "review page" in m:
        return "review"
    if "verification code" in m or "sign-in" in m:
        return "code"
    if "waiting for the company" in m:
        return "linkedin"
    if "required fields" in m or "needs her input" in m or "highlighted in red" in m:
        return "fields"
    return "other"


class Run:
    """One script for one person. Reads its output byte by byte so it can see Enter prompts
    (they have no newline at the end)."""

    def __init__(self, person, kind, cmd):
        self.person, self.kind, self.cmd = person, kind, cmd
        self.events, self.cond = [], threading.Condition()
        self.pause, self.job, self.done, self.code = None, None, False, None
        self.progress = None  # R23: latest @@progress dict for the current job
        self.results = []
        self.started = time.time()
        self._partial, self._msg = "", []
        self._stopping = False
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", HANDSOFF_WEB="1")
        # own process group, so stopping the run also stops Chromium and anything else it started
        group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
                 else {"start_new_session": True})
        self.proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, bufsize=0, **group)
        self.emit("start", {"cmd": " ".join(Path(c).name if i == 0 else c for i, c in enumerate(cmd))})
        threading.Thread(target=self._read, daemon=True).start()

    def emit(self, type_, data):
        with self.cond:
            self.events.append({"i": len(self.events), "type": type_, "t": time.strftime("%H:%M:%S"), **data})
            self.cond.notify_all()

    def _line(self, line):
        s = line.strip()
        if s.startswith("@@progress "):  # R23: machine line for the progress strip, never shown in the log
            try:
                data = json.loads(s[len("@@progress "):])
            except ValueError:
                data = None
            if isinstance(data, dict) and isinstance(data.get("stage"), str):
                self.progress = data
                self.emit("progress", {"progress": data})
            return
        self.emit("line", {"text": line})
        if s.startswith(">>>"):
            self._msg = [s[3:].strip()]
            if pause_kind(s) == "linkedin":
                self._set_pause("linkedin", s[3:].strip())
        elif self._msg and s and not s.startswith(("tabs I see", "[")):
            self._msg = (self._msg + [s])[-8:]
        m = re.match(r"== (.*)", s)
        if m:
            self.job = m.group(1)
            self.progress = None
            self._clear_pause()
            self.emit("job", {"job": self.job})
        m = re.match(r"-> ([\w?]+)", s)
        if m:
            self.results.append({"job": self.job, "status": m.group(1)})
            self.emit("result", {"job": self.job, "status": m.group(1)})
        if self.pause and self.pause["kind"] == "linkedin" and ("company site:" in s or s.startswith("->")):
            self._clear_pause()

    def _read(self):
        fd = self.proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            text = (self._partial + chunk.decode("utf-8", "replace")).replace("\r\n", "\n")
            *lines, self._partial = text.split("\n")
            for ln in lines:
                self._line(ln)
            if self._partial and PROMPT_END.search(self._partial):
                prompt = self._partial.strip()
                bare = re.match(r"press enter here when done", prompt, re.I)
                msg = "\n".join(self._msg) if (bare and self._msg) else prompt
                self._msg = []
                self.emit("line", {"text": self._partial})
                self._partial = ""
                if prompt.startswith("Apply?"):
                    self.send("y")  # web runs always pass --yes; answer just in case
                    continue
                self._set_pause(pause_kind(msg), msg)
        if self._partial:
            self._line(self._partial)
        self.code = self.proc.wait()
        self.done = True
        self.progress = None
        self._clear_pause()
        self.emit("end", {"code": self.code})

    def _set_pause(self, kind, msg):
        self.pause = {"kind": kind, "msg": msg, "job": self.job, "since": time.time()}
        self.emit("pause", dict(self.pause))

    def _clear_pause(self):
        if self.pause:
            self.pause = None
            self.emit("resume", {})

    def send(self, text):
        if self.done:
            return
        try:
            self.proc.stdin.write((text + "\n").encode())
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def cont(self, skip=False):
        was = self.pause
        if was and was["kind"] == "linkedin":
            if skip:
                self.send("s")
            return
        # clear first: the script can answer the Enter and print its next prompt before send() returns,
        # and clearing afterwards would wipe that new pause (the page would never see it)
        self._clear_pause()
        self.send("")

    def submitted(self):
        """The pause card's "I submitted it": the script marks the job submitted and goes on."""
        was = self.pause
        if not was or was["kind"] == "linkedin" or self.done:
            # never queued: a word left waiting would mark whichever job paused next
            raise ValueError("The run isn't paused on a job right now.")
        self._clear_pause()
        self.send("submitted")  # manual_submit.ANSWER

    def _signal_group(self, kill=False):
        try:
            if os.name == "nt":
                if kill:
                    self.proc.kill()
                else:
                    self.proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                os.killpg(self.proc.pid, signal.SIGKILL if kill else signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    def stop(self, grace=10, say="Stopped from the web page."):
        """Ask the run's whole process group to quit, kill it after `grace` seconds. Safe to call twice."""
        with self.cond:
            if self._stopping:
                return
            self._stopping = True
        if self.proc.poll() is None:
            self._signal_group()
            if say:
                self.emit("line", {"text": say})
            try:
                self.proc.wait(grace)
            except subprocess.TimeoutExpired:
                pass
        # the leader may be gone while a child (Chromium) lingers: end the group either way
        if os.name != "nt" or self.proc.poll() is None:
            self._signal_group(kill=True)

    def state(self):
        return {"person": self.person, "kind": self.kind, "pause": self.pause, "job": self.job,
                "done": self.done, "code": self.code, "results": self.results, "started": self.started,
                "events": len(self.events), "progress": self.progress, "now": time.time()}


RUNS = {}
LOCK = threading.Lock()


def active(name):
    r = RUNS.get(name)
    return r if r and not r.done else None


def queue_size(v):
    """R20: the 'Fill first, review after' size from the page: 1 to 10, or 0 for off (absent, 0, None, False)."""
    if v is None or v is False or v == 0:
        return 0
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 10:
        raise ValueError("Queue size must be 1 to 10.")
    return v


def start(name, kind, body):
    folder(name)
    with LOCK:
        if active(name):
            raise ValueError("This person already has a run going. Stop it or wait for it to finish.")
        if kind == "find":
            cmd = [sys.executable, "-u", "find_jobs.py"] + profile_args(name)
        else:
            cmd = [sys.executable, "-u", "apply.py", "--yes"] + profile_args(name)
            urls = [u for u in body.get("urls") or [] if isinstance(u, str) and u.startswith("http")]
            if urls:
                cmd += urls
            else:
                if body.get("retry"):
                    cmd.append("--retry")
                cmd += ["--limit", str(max(1, min(int(body.get("limit") or 5), 100)))]
                n = queue_size(body.get("queue"))
                if n:
                    cmd += ["--queue", str(n)]
        cmd = OVERRIDE_CMD(cmd) if OVERRIDE_CMD else cmd
        RUNS[name] = Run(name, kind, cmd)
        return RUNS[name]


OVERRIDE_CMD = None  # tests swap in a stand-in script


# ---------- tracker ----------

def tracker_file(name):
    return folder(name) / "tracker.csv"


def needs_approval(name):
    """Is require_approval on for this person? An unreadable profile counts as on."""
    f = folder(name) / "profile.yaml"
    try:
        return approval.required(yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {})
    except (yaml.YAMLError, ValueError, AttributeError):
        return True


def tracker(name):
    rows = load_rows(tracker_file(name))
    gated = needs_approval(name)
    counts = {s: 0 for s in offered(gated)}
    sent = history.sent_urls(folder(name)) if gated else ()
    for r in rows:
        status = r["status"]
        if gated:
            # what the page may offer; apply.py checks the same rule again before doing anything
            r["can_apply"] = approval.refusal(rows, r["url"], "url", sent) is None
            if status == "new" and not (r.get("approved_at") or "").strip():
                status = "review"  # shown and counted as waiting for approval; the file isn't changed
        counts[status] = counts.get(status, 0) + 1
    return {"rows": rows, "counts": counts, **({"approval": True} if gated else {})}


def check_idle(name):
    if active(name):
        raise ValueError("A run is going for this person. Change statuses after it ends (the run saves the tracker too).")


def change_many(name, urls, action, override=False):
    """Approve, or mark review / ineligible / skipped, one or many rows."""
    if not needs_approval(name):
        raise ValueError("Approval isn't turned on for this profile.")
    if not isinstance(urls, list) or not urls or not all(isinstance(u, str) for u in urls):
        raise ValueError("No jobs were picked.")
    with LOCK:  # a run can't start between the check and the save
        check_idle(name)
        rows = load_rows(tracker_file(name))
        done, refused = (approval.approve(rows, urls, override is True, history.sent_urls(folder(name)))
                         if action == "approve"
                         else approval.mark(rows, urls, action))
        if done:
            save_rows(rows, tracker_file(name))
    return {**tracker(name), "done": len(done), "refused": [{"url": u, "why": w} for u, w in refused]}


def set_status(name, url, status, note=None):
    gated = needs_approval(name)
    if status not in offered(gated):
        raise ValueError("Unknown status")
    if gated and status == "new":
        raise ValueError("This profile requires approval. Use Approve to put a job in To apply.")
    check_idle(name)
    rows = load_rows(tracker_file(name))
    hit = next((r for r in rows if r["url"] == url), None)
    if not hit:
        raise ValueError("That job isn't in the tracker.")
    hit["status"] = status
    if gated:
        hit["approved_at"] = ""  # any manual status change takes the approval back
    if note is not None:
        hit["notes"] = note
    save_rows(rows, tracker_file(name))


NOTE_MAX = 4000


CLOSES = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class OutcomeChanged(ValueError):
    """annotate(if_outcome=...) found a different outcome on disk: nothing was written."""


def annotate(name, url, interviewing=None, my_notes=None, closes=None, favorite=None, outcome=None, role=None,
             if_outcome=None):
    """The person's own flags and notes on one job (csvstore.USER_COLS). Allowed during a run: every other
    save keeps these columns as they are on disk (csvstore.save_rows). if_outcome (M2 inbox reader): write only
    when the row's outcome on disk still equals it, checked under LOCK, else raise OutcomeChanged."""
    if all(v is None for v in (interviewing, my_notes, closes, favorite, outcome, role)):
        raise ValueError("Nothing to save.")
    if interviewing is not None and not isinstance(interviewing, bool):
        raise ValueError("interviewing must be true or false.")
    if favorite is not None and not isinstance(favorite, bool):
        raise ValueError("favorite must be true or false.")
    if outcome is not None and outcome != "" and outcome not in job_labels.OUTCOMES:
        raise ValueError("Unknown outcome.")
    if role is not None and role != "" and role not in job_labels.ROLES:
        raise ValueError("Unknown role.")
    if my_notes is not None:
        if not isinstance(my_notes, str):
            raise ValueError("The note must be text.")
        my_notes = my_notes.replace("\r\n", "\n").strip()
        if len(my_notes) > NOTE_MAX:
            raise ValueError(f"Notes can be up to {NOTE_MAX} characters.")
    if closes is not None:  # closing date: YYYY-MM-DD, or "" to clear
        if not isinstance(closes, str):
            raise ValueError("Use a date like 2027-01-15.")
        closes = closes.strip()
        if closes:
            try:
                if not CLOSES.match(closes):
                    raise ValueError
                time.strptime(closes, "%Y-%m-%d")
            except ValueError:
                raise ValueError("Use a date like 2027-01-15.") from None
    with LOCK:
        rows = load_rows(tracker_file(name))
        hit = next((r for r in rows if r["url"] == url), None)
        if not hit:
            raise ValueError("That job isn't in the tracker.")
        if if_outcome is not None and (hit.get("outcome") or "").strip() != if_outcome:
            raise OutcomeChanged("The outcome was changed since.")
        if closes is not None:
            hit["closes"] = closes
        if interviewing is not None:
            hit["interviewing"] = "yes" if interviewing else ""
        if my_notes is not None:
            hit["my_notes"] = my_notes
        if favorite is not None:
            hit["favorite"] = "yes" if favorite else ""
        if outcome is not None:
            hit["outcome"] = outcome
        if role is not None:
            hit["role"] = role
        save_rows(rows, tracker_file(name), user_cols=True)


def _import_plan(name, body, rows):
    try:
        data = base64.b64decode(body.get("data") or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ValueError("The file didn't come through. Pick it again.") from e
    filename = os.path.basename(str(body.get("filename") or "sheet"))[:120]
    header, table = importer.read_table(filename, data)
    cols = body.get("columns") or {}
    actions = body.get("actions") or {}
    if not isinstance(cols, dict) or not isinstance(actions, dict):
        raise ValueError("Bad import settings.")
    return importer.plan(header, table, cols, actions, rows, source=filename)


def import_preview(name, body):
    p = _import_plan(name, body, load_rows(tracker_file(name)))
    p.pop("rows")
    return {**p, "fields": importer.FIELD_LABELS, "actions": list(importer.ACTIONS)}


def terminal_run(name):
    """Is an apply run going from Terminal (paths.lock's .run.lock with a live pid)?"""
    try:
        pid = int((folder(name) / ".run.lock").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return False
    return pid != os.getpid() and csvstore._running(pid)


def import_sheet(name, body):
    """Add / update tracker rows from the person's own spreadsheet. A copy of the tracker is kept first."""
    with LOCK:  # a run would save its own copy of the rows over the new ones
        check_idle(name)
        if terminal_run(name):
            raise ValueError("An apply run started from Terminal is going for this person. Import after it ends.")
        f = tracker_file(name)
        p = _import_plan(name, body, load_rows(f))
        if not (p["counts"]["add"] or p["counts"]["update"]):
            raise ValueError("Nothing to add or update.")
        if f.exists():
            shutil.copy2(f, f.with_name(f"tracker.before-import-{time.strftime('%Y%m%d-%H%M%S')}.csv"))
        save_rows(p["rows"], f, user_cols=True)
    return {**tracker(name), "imported": p["counts"]}


# ---------- HTTP ----------

class _Web:
    """This module as seen by webext handlers (web.folder, web.LOCK, ...). Reads the module's globals,
    so it also works when the module was loaded under another name (python web.py, or a test)."""

    def __getattr__(self, k):
        try:
            return globals()[k]
        except KeyError:
            raise AttributeError(k) from None


def _version():
    v = os.environ.get("HANDSOFF_VERSION")
    if v:
        return v
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                             timeout=3)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "dev"


def ping_info():
    """What /api/ping says (also read by doctor.py): who this is and whether a run is live."""
    return {"app": "HandsOff", "version": _version(),
            "release": os.environ.get("HANDSOFF_RELEASE_MODE") == "1",
            "data": str(DATA_ROOT), "busy": sum(1 for r in list(RUNS.values()) if not r.done),
            "pid": os.getpid()}


class Handler(BaseHTTPRequestHandler):
    server_version = "HandsOff"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", (headers or {}).get("Cache-Control", "no-store"))
        for k, v in (headers or {}).items():
            if k != "Cache-Control":
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _ext(self, method, path, name, args):
        """A route from webext.ROUTES: a dict goes out as JSON, a webext.Raw as it is."""
        try:
            out = webext.dispatch(_Web(), method, path, name, args)
        except webext.Conflict as e:  # R2
            return self._send(409, {"error": str(e)})
        if isinstance(out, webext.Raw):
            return self._send(200, out.data, out.ctype, out.headers)
        return self._send(200, out)

    def _ok_host(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _authed(self, q):
        return self.headers.get("X-Token") == TOKEN or (q.get("token") or [""])[0] == TOKEN

    def do_GET(self):
        if not self._ok_host():
            return self._send(403, {"error": "local only"})
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/oauth/email/callback" or (u.path == "/" and "state" in q and ("code" in q or "error" in q)):
            if not self._ok_host():
                return self._send(403, "Local only", "text/plain; charset=utf-8")
            import email_integration
            message, code = email_integration.callback(q)
            return self._send(code, ("<!doctype html><meta charset=utf-8><title>HandsOff email</title>"
                              "<body style='font:16px system-ui;background:#19171c;color:#eee;padding:48px'>" +
                              __import__("html").escape(message) + "</body>").encode(), "text/html; charset=utf-8")
        if u.path == "/api/ping":  # no token: the launcher asks before any page is loaded
            return self._send(200, ping_info())
        if u.path in ("/", "/index.html"):
            html = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if u.path in ("/favicon.png", "/favicon.ico"):
            return self._send(200, FAVICON.read_bytes(), "image/png")
        if u.path in STATIC:
            f, ctype = STATIC[u.path]
            return self._send(200, f.read_bytes(), ctype)
        m = APP_FILE.match(u.path)
        if m:  # feature scripts and styles, no token (like the font); the updater may swap them under a page
            f = APP_DIR / m.group(1)
            if not f.is_file():
                return self._send(404, {"error": "not found"})
            return self._send(200, f.read_bytes(), APP_TYPES[f.suffix[1:]], {"Cache-Control": "no-cache"})
        if u.path.startswith("/app/"):
            return self._send(404, {"error": "not found"})
        if not self._authed(q):
            return self._send(403, {"error": "bad token, reload the page"})
        name = (q.get("person") or [""])[0]
        try:
            if ("GET", u.path) in webext.ROUTES:
                return self._ext("GET", u.path, name, q)
            if u.path == "/api/people":
                out = []
                for n in people():
                    try:
                        t, problem = tracker(n)["counts"], {}
                    except csvstore.TrackerError as e:  # one damaged tracker mustn't hide everyone
                        t, problem = {}, {"tracker_error": str(e)}
                    r = RUNS.get(n)
                    out.append({"name": n, "label": "Me (root folder)" if n == ROOT_NAME else n,
                                "counts": t, "run": r.state() if r else None, **problem})
                return self._send(200, {"people": out})
            if u.path == "/api/tracker":
                return self._send(200, tracker(name))
            if u.path == "/api/profile":
                return self._send(200, profile_info(name))
            if u.path == "/api/update":
                return self._send(200, {"note": UPDATE["note"], "available": UPDATE["available"],
                                        "release": updater._release_mode()})
            if u.path == "/api/debug":
                f = folder(name) / "debug_fields.json"
                return self._send(200, {"text": f.read_text(encoding="utf-8") if f.exists() else ""})
            if u.path == "/api/events":
                return self._events(name, int((q.get("since") or ["0"])[0]))
        except KeyError as e:
            return self._send(404, {"error": str(e.args[0] if e.args else e)})
        except (csvstore.TrackerError, ValueError) as e:
            return self._send(400, {"error": str(e)})
        return self._send(404, {"error": "not found"})

    def _events(self, name, since):
        r = RUNS.get(name)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not r:
            self.wfile.write(b"event: none\ndata: {}\n\n")
            return
        i = since
        try:
            while True:
                with r.cond:
                    if i >= len(r.events):
                        r.cond.wait(15)
                    batch = r.events[i:]
                for e in batch:
                    self.wfile.write(f"data: {json.dumps(e)}\n\n".encode())
                    i += 1
                if not batch:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                if r.done and i >= len(r.events):
                    return
                if RUNS.get(name) is not r:
                    return
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_POST(self):
        if not self._ok_host():
            return self._send(403, {"error": "local only"})
        u = urlparse(self.path)
        if not self._authed({}):
            return self._send(403, {"error": "bad token, reload the page"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            max_size = {"/api/profile/upload": 30_000_000, "/api/move/import": 120_000_000,
                        "/api/profile/import-resume": 14_500_000}.get(u.path, 8_000_000)  # R19, M6
            if size > max_size:
                message = ("That move file is too large (up to 85 MB)." if u.path == "/api/move/import"
                           else "That resume is too large (up to 10 MB)." if u.path == "/api/profile/import-resume"
                           else "That request is too large. PDFs can be up to 20 MB." if max_size > 8_000_000
                           else "That's too big to send. Imports can be up to 5 MB.")
                return self._send(413, {"error": message})
            body = json.loads(self.rfile.read(size) or b"{}")
            name = body.get("person", "")
            if u.path == "/api/profiles":
                created = create_profile(body.get("name", ""))
                return self._send(201, {"name": created})
            if u.path == "/api/profile/upload":
                return self._send(200, upload_profile_file(name, body.get("field"), body.get("data")))
            if u.path == "/api/secrets":
                return self._send(200, save_secret(name, body.get("key"), body.get("value", "")))
            if ("POST", u.path) in webext.ROUTES:
                return self._ext("POST", u.path, name, body)
            if u.path == "/api/update":
                return self._send(200, update_now())
            if u.path == "/api/update/dismiss":
                UPDATE["note"] = None
                return self._send(200, {"ok": True})
            if u.path == "/api/find":
                return self._send(200, start(name, "find", body).state())
            if u.path == "/api/apply":
                return self._send(200, start(name, "apply", body).state())
            if u.path == "/api/submitted":
                r = active(name)
                if not r:
                    raise ValueError("Nothing is running for this person.")
                with LOCK:  # two clicks must not both get through
                    r.submitted()
                return self._send(200, r.state())
            if u.path in ("/api/continue", "/api/skip", "/api/stop"):
                r = active(name)
                if not r:
                    raise ValueError("Nothing is running for this person.")
                {"/api/continue": lambda: r.cont(), "/api/skip": lambda: r.cont(skip=True),
                 "/api/stop": lambda: threading.Thread(target=r.stop, daemon=True).start()}[u.path]()
                return self._send(200, r.state())
            if u.path == "/api/status":
                set_status(name, body["url"], body["status"], body.get("notes"))
                return self._send(200, tracker(name))
            if u.path == "/api/import/preview":
                return self._send(200, import_preview(name, body))
            if u.path == "/api/import":
                return self._send(200, import_sheet(name, body))
            if u.path == "/api/annotate":
                annotate(name, body.get("url"), body.get("interviewing"), body.get("my_notes"), body.get("closes"),
                         body.get("favorite"), body.get("outcome"), body.get("role"))
                return self._send(200, tracker(name))
            if u.path == "/api/approve":
                return self._send(200, change_many(name, body.get("urls"), "approve", body.get("override") is True))
            if u.path == "/api/mark":
                if body.get("status") not in approval.MARKS:
                    raise ValueError("Unknown status")
                return self._send(200, change_many(name, body.get("urls"), body["status"]))
            if u.path == "/api/profile":
                save_profile(name, body.get("raw", ""))
                return self._send(200, profile_info(name))
            if u.path == "/api/profile/basics":
                return self._send(200, save_profile_basics(name, body))
            if u.path == "/api/test-question":
                return self._send(200, {"result": test_question(name, body.get("question", ""))})
        except KeyError as e:
            return self._send(404, {"error": str(e.args[0] if e.args else e)})
        except (ValueError, subprocess.TimeoutExpired) as e:  # importer.ImportError_ is a ValueError
            return self._send(400, {"error": str(e)})
        return self._send(404, {"error": "not found"})


# ---------- updates (see updater.py) ----------

NOTE_STATES = ("updated", "updated_pkgs", "branch", "branch_ahead", "dirty", "ahead", "failed", "pkgs_failed", "no_venv", "no_access")
UPDATE = {"note": None, "available": False, "checked": None}  # what the page's banner shows
CHECK_EVERY = 30 * 60  # seconds between background checks for a newer main
RESTART_EXIT = 75  # exit code that tells bootstrap.sh "restart me and update"
SERVER = {}  # the running server, so an update from the page can restart it


def set_note(res):
    """Keep a start-up result the person should see (not 'up to date' or 'no internet')."""
    UPDATE["note"] = res.get("message") if res and res.get("state") in NOTE_STATES else None


def watch_for_updates(stop):
    """Background: every CHECK_EVERY seconds, fetch main and say if a clean update is waiting."""
    while not stop.wait(60 if UPDATE["checked"] is None else CHECK_EVERY):
        res = updater.check()
        UPDATE["checked"] = time.time()
        if res["state"] not in ("offline", "failed", "no_access"):  # keep the last answer while offline
            UPDATE["available"] = res["state"] == "available"


def update_now():
    """The page's Update button: refused during a run; on success the server restarts itself."""
    busy = [n for n, r in RUNS.items() if not r.done]
    if busy:
        raise ValueError("Wait until the run finishes (or stop it), then update.")
    if updater._release_mode():  # R3: bootstrap.sh downloads, verifies and starts the new version
        return release_restart()
    res = updater.update()
    if res["state"] not in ("updated", "updated_pkgs"):
        UPDATE["available"] = False
        raise ValueError(res.get("message") or "HandsOff couldn't update itself this time.")
    UPDATE["available"] = False
    srv = SERVER.get("srv")
    if srv:
        SERVER["restart"] = res
        threading.Timer(0.5, srv.shutdown).start()  # after this reply has gone out
    return {"restarting": bool(srv), "message": res["message"]}


def release_restart():
    """R3: ask the launcher for a restart. It sees the request file and exit code 75, then runs its
    whole check, verify, install and health-check path again. Nothing is downloaded here."""
    support = os.environ.get("HANDSOFF_SUPPORT_DIR")
    if not support:
        raise ValueError("HandsOff can't restart itself here. Close it and open it again.")
    try:
        tmp = Path(support) / "restart-request.tmp"
        tmp.write_text(f"{int(time.time())}\n")
        os.replace(tmp, Path(support) / "restart-request")
    except OSError as e:
        raise ValueError(f"HandsOff couldn't ask for a restart ({e}).")
    UPDATE["available"] = False
    srv = SERVER.get("srv")
    if srv:
        SERVER["exit_code"] = RESTART_EXIT
        threading.Timer(0.5, srv.shutdown).start()  # after this reply has gone out
    return {"restarting": bool(srv), "release": True,
            "message": "Restarting HandsOff to install the new version."}


def restart(note=None, open_browser=False):
    """Run web.py again (new code, same arguments). It won't update again or open another tab."""
    args = [a for a in sys.argv[1:] if a != "--no-open"] + ([] if open_browser else ["--no-open"])
    env = dict(os.environ, HANDSOFF_UPDATED="1", HANDSOFF_UPDATE_NOTE=note or "")
    cmd = [sys.executable, str(ROOT / "web.py"), *args]
    if os.name == "nt":  # no real exec on Windows: run it in this console and pass its exit code on
        sys.exit(subprocess.call(cmd, env=env))
    os.execve(sys.executable, cmd, env)


def setup_problems():
    """T25: plain-English reasons the runs would fail, checked before the server starts."""
    out = []
    if sys.prefix == getattr(sys, "base_prefix", sys.prefix) and not os.environ.get("VIRTUAL_ENV"):
        out.append("You're not in the project's venv. Run:  source venv/bin/activate  (Windows: venv\\Scripts\\activate)")
    for mod, fix in (("yaml", "pip install -r requirements.txt"), ("playwright", "pip install -r requirements.txt")):
        try:
            __import__(mod)
        except ImportError:
            out.append(f"Python package '{mod}' is missing. Run:  {fix}")
    return out


class Server(ThreadingHTTPServer):
    """The page asks for ~60 files at once. macOS resets connections past the listen queue (5 by default),
    so a feature script could silently fail to load (net::ERR_CONNECTION_RESET). 128 = macOS's somaxconn."""
    daemon_threads = True
    request_queue_size = 128

    def server_bind(self):
        # HTTPServer.server_bind asks DNS for this machine's full name (socket.getfqdn) before the port starts
        # listening. On a Mac with slow reverse DNS (GitHub's macOS runners, some home networks) that can stall
        # for 30 s or more. The name is only cosmetic, so skip the lookup.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def main():
    profile_layout.require_profiles(DATA_ROOT, allow_empty=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    srv = Server(("127.0.0.1", a.port), Handler)  # first, so a second copy stops here
    os.environ["HANDSOFF_PORT"] = str(a.port)
    srv.daemon_threads = True
    if os.environ.get("HANDSOFF_UPDATED"):  # this start came from an update: show its result
        os.environ.pop("HANDSOFF_UPDATED")
        UPDATE["note"] = os.environ.pop("HANDSOFF_UPDATE_NOTE", "") or None
    else:
        print("Checking for updates...", flush=True)
        res = updater.update()
        if res.get("message"):
            print(res["message"])
        if res["state"] in ("updated", "updated_pkgs"):
            srv.server_close()
            restart(res["message"], open_browser=not a.no_open)
        set_note(res)
    SERVER["srv"] = srv
    stop = threading.Event()
    threading.Thread(target=watch_for_updates, args=(stop,), daemon=True).start()
    url = f"http://127.0.0.1:{a.port}/"
    print(f"HandsOff is running at {url}  (Ctrl+C to stop)")
    for msg in setup_problems():
        print("  WARNING:", msg)
    if not people():
        print("No profiles yet. Create one first: python new_profile.py NAME")
    if not a.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    def _quit(signum, frame):
        # shutdown() waits for serve_forever, so it can't be called on the thread that runs it
        threading.Thread(target=srv.shutdown, daemon=True).start()
    for name in ("SIGTERM", "SIGHUP", "SIGBREAK"):
        if hasattr(signal, name):
            try:
                signal.signal(getattr(signal, name), _quit)
            except (ValueError, OSError):
                pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        live = [r for r in list(RUNS.values()) if not r.done]  # in parallel: 3 runs must not take 30 s
        ts = [threading.Thread(target=r.stop, kwargs={"say": "Stopped because HandsOff closed."}) for r in live]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    if SERVER.get("exit_code"):  # R3: release mode, the launcher restarts us
        srv.server_close()
        sys.exit(SERVER["exit_code"])
    if SERVER.get("restart"):  # the page's Update button: start the new version on the same port
        srv.server_close()
        print(SERVER["restart"]["message"], "Restarting...")
        restart(SERVER["restart"]["message"])


if __name__ == "__main__":
    main()

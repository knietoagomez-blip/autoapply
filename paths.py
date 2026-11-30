"""Which person is running, and where their files live.

Each applicant gets a folder:  profiles/<name>/
  profile.yaml, secrets.env, tracker.csv, accounts.json, browser-profile/,
  resume/transcript files, run.log, debug_fields.json, optional firms.yaml

Pick the person with  --profile NAME  (or AUTOAPPLY_PROFILE=NAME).
With exactly one folder in profiles/ you can leave it out.
The old root layout is supported through Jan 14, 2027; afterward move it with `python migrate.py --name NAME`.
"""
import os
import shutil
import sys
from pathlib import Path

import yaml
import profile_layout

ROOT = Path(__file__).resolve().parent
# Packaged builds keep mutable applicant data outside the replaceable app bundle. In a
# source checkout the default remains ROOT, preserving the existing developer workflow.
DATA_ROOT = Path(os.environ.get("HANDSOFF_DATA_DIR", ROOT)).expanduser().resolve()
PROFILES = DATA_ROOT / "profiles"

# Keys that belong to one person. Never borrowed from the shared root secrets.env
# or the shell when a profile is active, so one person's logins can't leak into another's run.
PERSONAL_KEYS = ("EMAIL_APP_PASSWORD", "EMAIL_ADDRESS", "EMAIL_IMAP_HOST", "WORKDAY_PASSWORD", "ICIMS_PASSWORD")
# R12: these (plus per-company ICIMS_PASSWORD__<CO> overrides) may live in the keychain (secret_store.py).


def shared_firms(root=None, data_root=None):
    """Return shared search settings, keeping a release copy outside the replaceable bundle."""
    root = Path(root or ROOT)
    data_root = Path(data_root or DATA_ROOT)
    if data_root == root:
        return root / "firms.yaml"

    target = data_root / "firms.yaml"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        source = root / "firms.yaml"
        with source.open("rb") as src:
            try:
                dst = target.open("xb")
            except FileExistsError:
                return target
            try:
                with dst:
                    shutil.copyfileobj(src, dst)
                target.chmod(source.stat().st_mode & 0o777)
            except Exception:
                target.unlink(missing_ok=True)
                raise
    return target


def _arg_profile(argv):
    for i, a in enumerate(argv):
        if a == "--profile" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--profile="):
            return a.split("=", 1)[1]
    return None


def list_profiles():
    return profile_layout.profiles(DATA_ROOT)


def require_profiles(data_root=None, today=None, allow_empty=False):
    """Fail before a CLI command reads settings or opens a tracker without a supported profile."""
    return profile_layout.require_profiles(data_root or DATA_ROOT, today=today, allow_empty=allow_empty)


def _pick(argv=None):
    name = _arg_profile(sys.argv if argv is None else argv) or os.environ.get("AUTOAPPLY_PROFILE")
    have = list_profiles()
    if name == "all":
        return "all"
    if name:
        if name not in have:
            raise SystemExit(f"No profile '{name}'. Have: {', '.join(have) or 'none'}. "
                             f"Create one with: python new_profile.py {name}")
        return name
    if len(have) == 1:
        return have[0]
    if len(have) > 1:
        raise SystemExit(f"Several profiles ({', '.join(have)}). Pick one with --profile NAME.")
    return None  # old single-person layout


class Person:
    """All file locations for one applicant (name=None means the old root layout)."""

    def __init__(self, name):
        if name is None and not profile_layout.legacy_allowed():
            print(profile_layout.ROOT_MIGRATION_MESSAGE, file=sys.stderr)
            raise SystemExit(2)
        self.name = name
        self.dir = PROFILES / name if name else DATA_ROOT
        d = self.dir
        self.profile = d / "profile.yaml"
        self.secrets = d / "secrets.env"
        self.tracker = d / "tracker.csv"
        self.accounts = d / "accounts.json"
        self.browser = d / "browser-profile"
        self.run_log = d / "run.log"
        self.debug = d / "debug_fields.json"
        self.firms = d / "firms.yaml" if (d / "firms.yaml").exists() else shared_firms()

    def file(self, p):
        """Resolve a file named in profile.yaml (resume.pdf etc.): the person's folder first, then the repo root."""
        if not p:
            return p
        p = Path(os.path.expanduser(str(p)))
        if p.is_absolute():
            return str(p)
        for base in (self.dir, ROOT):
            if (base / p).exists():
                return str(base / p)
        return str(self.dir / p)

    def load_profile(self):
        if not self.profile.exists():
            raise SystemExit(f"Missing {self.profile}. Copy profile.example.yaml there and fill it in.")
        prof = yaml.safe_load(self.profile.read_text(encoding="utf-8")) or {}
        for k in ("resume_path", "transcript_path", "cover_letter_path"):
            if prof.get(k):
                prof[k] = self.file(prof[k])
        for k in ("resume_alt_paths", "transcript_alt_paths", "cover_letter_alt_paths"):  # file_limits.py
            alts = prof.get(k)
            if alts:
                prof[k] = [self.file(x) for x in ([alts] if isinstance(alts, str) else alts) if x]
        return prof

    def load_secrets(self):
        from envfile import load_secrets
        if self.name is None:
            load_secrets(DATA_ROOT / "secrets.env")
            return
        import secret_store
        # shared keys only (Apify, Firecrawl): the shared file wins for those, as before
        load_secrets(DATA_ROOT / "secrets.env", skip=secret_store.is_personal)
        for k in [k for k in os.environ if secret_store.is_personal(k)]:
            os.environ.pop(k, None)
        load_secrets(self.secrets)
        for k, v in secret_store.values(self.name).items():  # R12: for personal keys the keychain wins
            os.environ[k] = v

    def label(self):
        return self.name or "(root folder)"

    @property
    def lockfile(self):
        return self.dir / ".run.lock"

    def run_holder(self):
        """PID of a live apply run for this person, or None."""
        try:
            pid = int(self.lockfile.read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return None
        if pid == os.getpid():
            return None
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except PermissionError:
            pass
        return pid

    def lock(self):
        """Claim this person for an apply run. Exits if another run (terminal or web app) has them."""
        import atexit
        pid = self.run_holder()
        if pid:
            raise SystemExit(f"Another apply run is going for {self.label()} (pid {pid}). "
                             "Wait for it to finish or stop it first.")
        self.lockfile.write_text(str(os.getpid()))

        def release():
            try:
                if self.lockfile.read_text().strip() == str(os.getpid()):
                    self.lockfile.unlink()
            except OSError:
                pass
        atexit.register(release)


_SCRIPT = Path(sys.argv[0]).name
_NO_PROFILES_AFTER_CUTOFF = not list_profiles() and not profile_layout.legacy_allowed()
NAME = None if _SCRIPT == "new_profile.py" or _NO_PROFILES_AFTER_CUTOFF else _pick()
if NAME == "all" and _SCRIPT != "find_jobs.py":
    raise SystemExit("--profile all only works with find_jobs.py. Apply runs one person at a time.")
if _SCRIPT == "new_profile.py" or _NO_PROFILES_AFTER_CUTOFF:
    # Setup and guarded CLI entry points must not create Person(None), which would
    # activate the root layout or copy shared settings before their own checks run.
    ACTIVE = None
    EVERYONE = []
elif NAME == "all":
    ACTIVE = None  # find_jobs.py --profile all handles each person itself
    EVERYONE = [Person(n) for n in list_profiles()]
else:
    ACTIVE = Person(NAME)
    EVERYONE = [ACTIVE]

"""Small, side-effect-free checks for the HandsOff on-disk profile layout."""
from datetime import date
from pathlib import Path
import re
import sys


ROOT_LAYOUT_CUTOFF = date(2027, 1, 15)
PROFILE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,30}\Z")
ROOT_MIGRATION_MESSAGE = (
    "The old root profile layout is no longer supported. Run `python migrate.py --name NAME` "
    "to copy it into profiles/NAME."
)
CREATE_PROFILE_MESSAGE = "No profiles yet. Create one first: python new_profile.py NAME"


def profiles(data_root):
    """Return named profile folders with a profile marker, excluding symlinked folders/files."""
    base = Path(data_root).expanduser() / "profiles"
    try:
        entries = list(base.iterdir())
    except OSError:
        return []
    return sorted(p.name for p in entries
                  if p.name != "all" and PROFILE_NAME.fullmatch(p.name)
                  and p.is_dir() and not p.is_symlink()
                  and (p / "profile.yaml").exists() and not (p / "profile.yaml").is_symlink())


def root_layout_present(data_root):
    """Root-layout markers are the personal profile or tracker, never shared settings."""
    root = Path(data_root).expanduser()
    return any((root / name).exists() for name in ("profile.yaml", "tracker.csv"))


def legacy_allowed(today=None):
    """The legacy root layout remains supported through Jan 14, 2027."""
    return (today or date.today()) < ROOT_LAYOUT_CUTOFF


def require_profiles(data_root, today=None, allow_empty=False):
    """Validate startup layout, printing one actionable line before exiting with status 2."""
    names = profiles(data_root)
    if names:
        return names
    if root_layout_present(data_root) and not legacy_allowed(today):
        print(ROOT_MIGRATION_MESSAGE, file=sys.stderr)
        raise SystemExit(2)
    if allow_empty or legacy_allowed(today):
        return names
    print(CREATE_PROFILE_MESSAGE, file=sys.stderr)
    raise SystemExit(2)

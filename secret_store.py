"""Personal passwords in the system keychain (R12).

Keychain entries: service "HandsOff", account "<person>:<key>". The keychain can't list its entries, so
one more entry, "<person>:__keys__", holds the JSON list of key names stored for that person.

Only personal keys go here (paths.PERSONAL_KEYS plus the per-company iCIMS overrides
ICIMS_PASSWORD__<COMPANY>). Shared keys (Apify, Firecrawl) stay in the root secrets.env.

No keychain (no backend, Linux CI, HANDSOFF_NO_KEYCHAIN=1, or CI set) = every function here is a no-op
and the caller keeps using secrets.env exactly as before. Stdlib + keyring only; never imports paths.py
(web.py must not import it).
"""
import json
import os
import re
from pathlib import Path

SERVICE = "HandsOff"
INDEX = "__keys__"
PERSONAL_KEYS = ("EMAIL_APP_PASSWORD", "EMAIL_ADDRESS", "EMAIL_IMAP_HOST", "WORKDAY_PASSWORD", "ICIMS_PASSWORD")
OVERRIDE_PREFIX = "ICIMS_PASSWORD__"  # logins.override_key(company)
_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")

_forced = None  # tests: use(backend) swaps in a fake keyring, never the machine's


def use(backend):
    """Tests only: route every call to `backend` (get_password / set_password / delete_password), or None."""
    global _forced
    _forced = backend


def is_personal(key):
    key = str(key or "")
    return key in PERSONAL_KEYS or (key.startswith(OVERRIDE_PREFIX) and len(key) > len(OVERRIDE_PREFIX))


def _backend():
    if _forced is not None:
        return _forced
    if os.environ.get("HANDSOFF_NO_KEYCHAIN") == "1":
        return None
    # Test runs (CI=1 locally, CI=true on GitHub) never touch the machine's keychain.
    if os.environ.get("CI") and not os.environ.get("PYTHON_KEYRING_BACKEND"):
        return None
    try:
        import keyring
        kr = keyring.get_keyring()
        if float(getattr(kr, "priority", 0) or 0) <= 0:
            return None
        return kr
    except Exception:
        return None


def available():
    return _backend() is not None


def _account(person, key):
    return f"{person}:{key}"


def _ok_person(person):
    return bool(person) and not str(person).startswith("_")  # "_root" (old layout) stays in secrets.env


def _read_index(kr, person):
    try:
        raw = kr.get_password(SERVICE, _account(person, INDEX))
        names = json.loads(raw) if raw else []
        return [n for n in names if isinstance(n, str) and is_personal(n)]
    except Exception:
        return []


def _write_index(kr, person, names):
    names = sorted(dict.fromkeys(names))
    if names:
        kr.set_password(SERVICE, _account(person, INDEX), json.dumps(names))
    else:
        try:
            kr.delete_password(SERVICE, _account(person, INDEX))
        except Exception:
            pass


def names(person):
    """Key names stored for this person (never values). [] without a keychain."""
    kr = _backend()
    if kr is None or not _ok_person(person):
        return []
    return _read_index(kr, person)


def get(person, key):
    kr = _backend()
    if kr is None or not _ok_person(person) or not is_personal(key):
        return None
    try:
        return kr.get_password(SERVICE, _account(person, key)) or None
    except Exception:
        return None


def get_checked(person, key):
    """Like get(), but surface backend read errors to a caller that must not overwrite unknown data."""
    kr = _backend()
    if kr is None or not _ok_person(person) or not is_personal(key):
        return None
    return kr.get_password(SERVICE, _account(person, key)) or None


def set(person, key, value):  # noqa: A001 (spec name)
    """Store a personal key. True when the keychain has it afterwards; False = caller keeps the file."""
    kr = _backend()
    value = str(value or "")
    if kr is None or not _ok_person(person) or not is_personal(key) or not _KEY_RE.match(key) or not value:
        return False
    try:
        kr.set_password(SERVICE, _account(person, key), value)
        if kr.get_password(SERVICE, _account(person, key)) != value:
            return False
        _write_index(kr, person, _read_index(kr, person) + [key])
        return True
    except Exception:
        return False


def delete(person, key):
    kr = _backend()
    if kr is None or not _ok_person(person):
        return False
    try:
        kr.delete_password(SERVICE, _account(person, key))
    except Exception:
        pass
    try:
        _write_index(kr, person, [n for n in _read_index(kr, person) if n != key])
    except Exception:
        return False
    return True


def values(person):
    """{key: value} of everything stored for this person (support.py redaction, paths.load_secrets)."""
    out = {}
    for k in names(person):
        v = get(person, k)
        if v:
            out[k] = v
    return out


# ---------- secrets.env helpers ----------

def _key_of(line):
    return line.split("=", 1)[0].strip().removeprefix("export ").strip()


def plain_keys(env_file):
    """Personal keys with a value in this secrets.env (names only)."""
    try:
        lines = Path(env_file).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = _key_of(s), s.split("=", 1)[1].strip().strip("'\"")
        if v and is_personal(k) and k not in out:
            out.append(k)
    return out


def _file_value(env_file, key):
    value = None
    for line in Path(env_file).read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s and _key_of(s) == key:
            value = s.split("=", 1)[1].strip().strip("'\"")
    return value


def drop_lines(env_file, keys):
    """Remove KEY= lines for `keys` from the file, keeping every other line (comments too). 0600."""
    p = Path(env_file)
    if not p.exists():
        return
    keys = {str(k) for k in keys}
    old = p.read_text(encoding="utf-8").splitlines()
    kept = [line for line in old if not ("=" in line and not line.strip().startswith("#") and _key_of(line) in keys)]
    if kept == old:
        return
    p.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    os.chmod(p, 0o600)


def move_plan(person, env_file):
    """Dry list for the "Move my passwords to the keychain" button."""
    ok = available() and _ok_person(person)
    return {"available": ok, "keys": plain_keys(env_file) if ok else []}


def move(person, env_file):
    """Copy each personal key from secrets.env into the keychain, check it reads back, then drop its line.
    A key that doesn't make it stays in the file. Returns {"moved": [...], "kept": [...]}."""
    if not available() or not _ok_person(person):
        raise ValueError("No keychain on this computer. Passwords stay in secrets.env.")
    moved, kept = [], []
    for k in plain_keys(env_file):
        v = _file_value(env_file, k)
        if v and set(person, k, v) and get(person, k) == v:
            moved.append(k)
        else:
            kept.append(k)
    drop_lines(env_file, moved)
    return {"moved": moved, "kept": kept}


# ---------- web routes (webext.ROUTES) ----------

def _env_file(web, name):
    return Path(web.folder(name)) / "secrets.env"


def handle_get(web, name, args):
    if name == getattr(web, "ROOT_NAME", "_root"):
        return {"available": False, "keys": []}
    return move_plan(name, _env_file(web, name))


def handle_post(web, name, args):
    if name == getattr(web, "ROOT_NAME", "_root"):
        raise ValueError("The old single-folder layout keeps passwords in secrets.env.")
    return move(name, _env_file(web, name))

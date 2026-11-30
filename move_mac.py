"""R19: move one person to a new Mac. Export = one encrypted file, import = a new profile folder.

Export: the person's folder (no browser-profile/, no live picture, no caches or lock files) plus a manifest
with each file's SHA-256, packed as tar and encrypted with
  openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt
(present on every Mac; the passphrase goes through an environment variable, never the command line).
Passwords kept in the keychain don't travel by themselves: they go in only when the person ticks
"include passwords" (then keychain.json inside the encrypted file).

Import: decrypts into a temporary folder next to profiles/, checks every file against the manifest, and
only then renames it into place. A wrong passphrase or a damaged file leaves nothing behind. An existing
person is never overwritten: import under a new name instead. Stdlib + openssl only.

CLI:  python move_mac.py export NAME OUT.handsoff [--include-passwords]
      python move_mac.py import FILE.handsoff [--as NEW_NAME]
(the passphrase is asked for, or read from HANDSOFF_MOVE_PASSPHRASE)
Routes (webext.ROUTES): POST /api/move/export, GET /api/move/download, POST /api/move/import.
"""
import base64
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

MANIFEST = "handsoff-move.json"
KEYCHAIN = "keychain.json"
FORMAT = 1
ITER = "600000"
SKIP_DIRS = {"browser-profile", "__pycache__", "filled_fields", ".git"}
SKIP_FILES = {"live.jpg", "live.jpg.tmp", "live.json", ".run.lock", ".DS_Store", "filled_fields.json"}
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,30}")
MIN_PASS = 8
MAX_TAR_BYTES = 85 * 1024 * 1024  # fits the web route's 120 MB base64 request limit
MAX_BLOB_BYTES = MAX_TAR_BYTES + 32  # OpenSSL salt and PKCS#7 padding
MAX_FILES = 20_000
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
EXPORTS = "exports"
KEEP = 3


class MoveError(ValueError):
    pass


def openssl():
    exe = shutil.which("openssl")
    if not exe:
        raise MoveError("openssl isn't installed on this computer, so HandsOff can't encrypt or decrypt the file.")
    return exe


def _crypt(data, passphrase, decrypt):
    if len(passphrase or "") < MIN_PASS:
        raise MoveError(f"Use a passphrase of at least {MIN_PASS} characters.")
    args = [openssl(), "enc", "-aes-256-cbc", "-pbkdf2", "-iter", ITER, "-md", "sha256", "-salt",
            "-pass", "env:HANDSOFF_MOVE_PASS"] + (["-d"] if decrypt else [])
    env = {**os.environ, "HANDSOFF_MOVE_PASS": passphrase}
    r = subprocess.run(args, input=data, capture_output=True, env=env, timeout=300)
    if r.returncode != 0:
        if decrypt:
            raise MoveError("Wrong passphrase, or the file is damaged.")
        raise MoveError("Encryption failed: " + r.stderr.decode("utf-8", "replace").strip()[:200])
    return r.stdout


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def files_of(folder):
    """Relative paths that go in an export (sorted). Symlinks are left out."""
    folder = Path(folder)
    out = []
    for root, dirs, files in os.walk(folder, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not Path(root, d).is_symlink())
        for f in sorted(files):
            p = Path(root, f)
            if f in SKIP_FILES or f.endswith((".tmp", ".lock")) or p.is_symlink() or not p.is_file():
                continue
            out.append(p.relative_to(folder).as_posix())
    return out


def pack(folder, person, secrets=None):
    """tar bytes: the files, the manifest, and keychain.json when secrets is a non-empty dict."""
    folder = Path(folder)
    buf = io.BytesIO()
    manifest = {"format": FORMAT, "app": "HandsOff", "person": person, "created": date.today().isoformat(), "files": {}}
    with tarfile.open(fileobj=buf, mode="w") as tar:
        def add(name, data):
            info = tarfile.TarInfo("data/" + name)
            info.size, info.mode, info.mtime = len(data), 0o600, 0
            tar.addfile(info, io.BytesIO(data))
            manifest["files"][name] = _sha(data)
        rel_files = files_of(folder)
        if len(rel_files) + bool(secrets) > MAX_FILES:
            raise MoveError("This profile has too many files to move in one file.")
        if secrets and any(rel.casefold() == KEYCHAIN.casefold() for rel in rel_files):
            raise MoveError("This profile has a reserved file name that can't be exported with passwords included.")
        total = 0
        for rel in rel_files:
            with (folder / rel).open("rb") as source:
                data = source.read(MAX_TAR_BYTES - total + 1)
            total += len(data)
            if total > MAX_TAR_BYTES:
                raise MoveError("This profile is too large to move in one file (up to 85 MB).")
            add(rel, data)
        if secrets:
            data = json.dumps(secrets, sort_keys=True).encode("utf-8")
            total += len(data)
            if total > MAX_TAR_BYTES:
                raise MoveError("This profile is too large to move in one file (up to 85 MB).")
            add(KEYCHAIN, data)
        meta = json.dumps(manifest, indent=1, sort_keys=True).encode("utf-8")
        if len(meta) > MAX_MANIFEST_BYTES:
            raise MoveError("This profile has too many files to move in one file.")
        info = tarfile.TarInfo(MANIFEST)
        info.size, info.mode = len(meta), 0o600
        tar.addfile(info, io.BytesIO(meta))
    packed = buf.getvalue()
    if len(packed) > MAX_TAR_BYTES:
        raise MoveError("This profile is too large to move in one file (up to 85 MB).")
    return packed


def export(folder, person, passphrase, secrets=None):
    return _crypt(pack(folder, person, secrets), passphrase, decrypt=False)


def _unpack(tar_bytes):
    """{relative path: bytes} and the manifest, after every check. Raises MoveError."""
    if len(tar_bytes) > MAX_TAR_BYTES:
        raise MoveError("This move file is too large (up to 85 MB).")
    try:
        tar = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:")
        members = tar.getmembers()
    except (tarfile.TarError, OSError, EOFError, ValueError, UnicodeError):
        raise MoveError("Wrong passphrase, or the file is damaged.")
    try:
        with tar:
            manifests = [m for m in members if m.name == MANIFEST]
            if len(manifests) != 1 or not manifests[0].isfile() or manifests[0].size > MAX_MANIFEST_BYTES:
                raise MoveError("This isn't a HandsOff move file.")
            if len(members) > MAX_FILES + 1:
                raise MoveError("This move file has too many files.")
            meta = tar.extractfile(manifests[0])
            if meta is None:
                raise MoveError("This isn't a HandsOff move file.")
            manifest = json.loads(meta.read(MAX_MANIFEST_BYTES + 1))
            if (not isinstance(manifest, dict) or manifest.get("format") != FORMAT
                    or not isinstance(manifest.get("files"), dict)):
                raise MoveError("This move file was made by a different version of HandsOff.")
            expected = manifest["files"]
            if len(expected) > MAX_FILES:
                raise MoveError("This move file has too many files.")
            for rel, digest in expected.items():
                if (not isinstance(rel, str) or not _safe_archive_path(rel)
                        or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                    raise MoveError("The file has an entry HandsOff won't unpack.")
            out, seen, file_keys, dir_keys, total = {}, set(), set(), set(), 0
            for m in members:
                if m is manifests[0]:
                    continue
                rel = m.name[5:] if m.name.startswith("data/") else None
                if (not m.isfile() or not rel or not _safe_archive_path(rel)
                        or rel in seen or m.size < 0 or m.size > MAX_TAR_BYTES):
                    raise MoveError("The file has an entry HandsOff won't unpack.")
                seen.add(rel)
                key = tuple(unicodedata.normalize("NFC", part).casefold() for part in rel.split("/"))
                prefixes = {key[:i] for i in range(1, len(key))}
                if key in file_keys or key in dir_keys or prefixes & file_keys:
                    raise MoveError("The file has entries that overlap on this computer.")
                file_keys.add(key)
                dir_keys.update(prefixes)
                total += m.size
                if total > MAX_TAR_BYTES:
                    raise MoveError("This move file is too large (up to 85 MB).")
                stream = tar.extractfile(m)
                if stream is None:
                    raise MoveError("The file is damaged (a check didn't match).")
                data = stream.read(MAX_TAR_BYTES + 1)
                if len(data) != m.size or expected.get(rel) != _sha(data):
                    raise MoveError("The file is damaged (a check didn't match).")
                out[rel] = data
            if seen != set(expected):
                raise MoveError("The file is damaged (files are missing).")
        return out, manifest
    except MoveError:
        raise
    except (tarfile.TarError, OSError, EOFError, ValueError, UnicodeError) as exc:
        raise MoveError("Wrong passphrase, or the file is damaged.") from exc


def _safe_archive_path(rel):
    """Accept only canonical, relative POSIX paths, so aliases cannot overwrite one extracted file."""
    if not rel or rel.startswith("/") or "\\" in rel or "\x00" in rel:
        return False
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    if posixpath.normpath(rel) != rel:
        return False
    return True


def read(blob, passphrase):
    if len(blob) > MAX_BLOB_BYTES:
        raise MoveError("This move file is too large (up to 85 MB).")
    return _unpack(_crypt(blob, passphrase, decrypt=True))


def install(profiles, blob, passphrase, new_name=None, store=None):
    """Unpack into profiles/<name>. Returns {"person", "files", "passwords"}. Nothing is left on failure."""
    files, manifest = read(blob, passphrase)
    name = str(new_name or manifest.get("person") or "").strip().lower()
    if not NAME_RE.fullmatch(name) or name == "all":
        raise MoveError("Choose a short name using letters, numbers, hyphens or underscores.")
    profiles = Path(profiles)
    dest = profiles / name
    if os.path.lexists(dest):
        raise MoveError(f"A profile named {name} already exists. Import it under a new name.")
    if "profile.yaml" not in files:
        raise MoveError("The file has no profile.yaml.")
    secrets = {}
    if KEYCHAIN in files:
        try:
            raw_secrets = json.loads(files.pop(KEYCHAIN))
        except (ValueError, UnicodeDecodeError):
            raise MoveError("The file is damaged (passwords can't be read).")
        secrets = _valid_secrets(raw_secrets)
    secret_plan = _secret_restore_plan(name, secrets, store)
    profiles.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".import-{name}-", dir=profiles.parent))  # not listed as a person
    stored = []
    claimed_dest = False
    try:
        os.chmod(tmp, 0o700)
        for rel, data in files.items():
            p = tmp / rel
            p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(p.parent, 0o700)
            p.write_bytes(data)
            os.chmod(p, 0o600)
        _, stored = _restore_secrets(tmp, name, secrets, store, secret_plan)
        # mkdir is an atomic no-replace claim: POSIX rename(tmp, dest) can replace an existing
        # empty directory if another importer wins the race after the check above.
        os.mkdir(dest, 0o700)
        claimed_dest = True
        os.chmod(dest, 0o700)
        try:
            children = sorted(tmp.iterdir(), key=lambda p: (p.name == "profile.yaml", p.name))
            for child in children:  # profile.yaml last, so the profile isn't visible until complete
                os.rename(child, dest / child.name)
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            claimed_dest = False
            raise
        shutil.rmtree(tmp, ignore_errors=True)
    except BaseException as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        if claimed_dest:
            shutil.rmtree(dest, ignore_errors=True)
        rollback_ok = _delete_restored_secrets(store, name, stored)
        if stored and not rollback_ok and not isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise MoveError("The profile wasn't installed, but keychain rollback couldn't be verified. Check the keychain before retrying.") from exc
        if isinstance(exc, (MoveError, KeyboardInterrupt, SystemExit)):
            raise
        raise MoveError("The profile couldn't be installed. No profile was added.") from exc
    return {"person": name, "files": len(files), "passwords": list(secrets)}


def _valid_secrets(secrets):
    """Validate an optional keychain payload before creating any directories or writing files."""
    import secret_store
    if not isinstance(secrets, dict):
        raise MoveError("The file is damaged (passwords can't be read).")
    out = {}
    for key, value in secrets.items():
        if not secret_store.is_personal(key):  # shared tokens are never imported from this payload
            continue
        if (not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or not isinstance(value, str) or not value):
            raise MoveError("The file is damaged (passwords can't be read).")
        out[key] = value
    return out


def _secret_restore_plan(name, secrets, store):
    """Read keychain state before creating profile data; never overwrite a different existing value."""
    import secret_store
    store = secret_store if store is None else store
    keys = list(secrets)
    try:
        available = bool(store.available())
    except Exception as exc:
        raise MoveError("Couldn't check keychain availability. No profile was added.") from exc
    previous = {}
    if available:
        try:
            # Snapshot every key before writing any. If an old value can't be read, don't risk
            # overwriting it; abort before the new profile is visible.
            previous = {key: _checked_secret_get(store, name, key) for key in keys}
        except Exception as exc:
            raise MoveError("Couldn't check existing keychain passwords. No profile was added.") from exc
        if any(old not in (None, secrets[key]) for key, old in previous.items()):
            raise MoveError("Passwords already exist in the keychain for that name. Import under a new name.")
    if not available and any(not _env_safe_value(value) for value in secrets.values()):
        raise MoveError("A password can't be saved safely without a working keychain. No profile was added.")
    return store, available, previous


def _restore_secrets(dest, name, secrets, store, plan=None):
    """Keychain when there is one, else secrets.env. Returns (all keys, keys stored in keychain)."""
    store, available, previous = plan or _secret_restore_plan(name, secrets, store)
    keys = list(secrets)
    plain, stored = [], []
    for key in keys:
        old = previous.get(key)
        if available and old == secrets[key]:
            stored.append((key, old))
            continue
        try:
            saved = available and bool(store.set(name, key, secrets[key]))
        except Exception:
            saved = False
        if saved:
            try:
                saved = _checked_secret_get(store, name, key) == secrets[key]
            except Exception:
                saved = False
            if saved:
                stored.append((key, old))
                continue
        if available and not _restore_one_secret(store, name, key, old):
            rollback_ok = _delete_restored_secrets(store, name, stored)
            detail = " No profile was added." if rollback_ok else " Keychain rollback couldn't be verified. Check the keychain before retrying."
            raise MoveError("Keychain access failed and its previous value couldn't be verified." + detail)
        plain.append(key)

    # envfile.load_secrets reads KEY=value lines and strips surrounding whitespace/quotes.
    # Refuse values it cannot round-trip safely instead of writing injected or altered lines.
    if any(not _env_safe_value(secrets[key]) for key in plain):
        if not _delete_restored_secrets(store, name, stored):
            raise MoveError("A password can't be saved safely, and keychain rollback couldn't be verified.")
        raise MoveError("A password can't be saved safely without a working keychain. No profile was added.")

    keychain_keys = [key for key, _ in stored]
    if plain or keychain_keys:
        env = dest / "secrets.env"
        try:
            old_lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
            remove = set(plain) | set(keychain_keys)
            old_lines = [line for line in old_lines if line.split("=", 1)[0].strip() not in remove]
            new_lines = old_lines + [f"{k}={secrets[k]}" for k in plain]
            if new_lines or env.exists():
                env.write_text("\n".join(new_lines) + ("\n" if new_lines else ""), encoding="utf-8")
                os.chmod(env, 0o600)
        except Exception as exc:
            restored = _delete_restored_secrets(store, name, stored)
            detail = " No profile was added." if restored else " Keychain rollback couldn't be verified."
            raise MoveError("Passwords couldn't be restored." + detail) from exc
    return keys, stored


def _env_safe_value(value):
    return (isinstance(value, str) and bool(value) and value == value.strip()
            and not any(ch in value for ch in ("\r", "\n", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85",
                                                "\u2028", "\u2029", "\x00"))
            and value[0] not in "'\"" and value[-1] not in "'\"")


def _delete_restored_secrets(store, name, keys):
    if not keys:
        return True
    import secret_store
    store = secret_store if store is None else store
    ok = True
    for key, previous in keys:
        if not _restore_one_secret(store, name, key, previous):
            ok = False
    return ok


def _restore_one_secret(store, name, key, previous):
    try:
        if previous is None:
            store.delete(name, key)
            return _checked_secret_get(store, name, key) is None
        store.set(name, key, previous)
        return _checked_secret_get(store, name, key) == previous
    except Exception:
        return False


def _checked_secret_get(store, name, key):
    import secret_store
    reader = secret_store.get_checked if store is secret_store else store.get
    return reader(name, key)


# ---------- web routes ----------

def _exports(web):
    d = Path(web.DATA_ROOT) / EXPORTS
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def file_name(person):
    return f"HandsOff-{person}-{date.today().isoformat()}.handsoff"


def handle_export(web, name, args):
    if name == getattr(web, "ROOT_NAME", "_root"):
        raise MoveError("Move the old single-folder layout to a profile first (Settings > Copy data).")
    with web.LOCK:
        web.check_idle(name)
        folder = web.folder(name)
        secrets = None
        if args.get("include_passwords"):
            import secret_store
            secrets = secret_store.values(name)
        blob = export(folder, name, str(args.get("passphrase") or ""), secrets)
    d = _exports(web)
    out = d / file_name(name)
    out.write_bytes(blob)
    os.chmod(out, 0o600)
    for old in sorted(d.glob("*.handsoff"), key=lambda p: p.stat().st_mtime)[:-KEEP]:
        old.unlink(missing_ok=True)
    return {"file": out.name, "bytes": len(blob), "passwords": len(secrets or {})}


def _export_path(web, fname):
    fname = str(fname or "")
    if not re.fullmatch(r"HandsOff-[a-z0-9_-]{1,31}-\d{4}-\d{2}-\d{2}\.handsoff", fname):
        raise KeyError("No such export.")
    p = Path(web.DATA_ROOT) / EXPORTS / fname
    if not p.is_file():
        raise KeyError("No such export.")
    return p


def handle_download(web, name, args):
    from webext import Raw
    f = args.get("file")
    p = _export_path(web, f[0] if isinstance(f, list) else f)
    return Raw(p.read_bytes(), "application/octet-stream", {"Content-Disposition": f'attachment; filename="{p.name}"'})


def handle_import(web, name, args):
    try:
        blob = base64.b64decode(str(args.get("data") or ""), validate=True)
    except ValueError:
        raise MoveError("The file couldn't be read.")
    if not blob:
        raise MoveError("Choose a .handsoff file.")
    with web.LOCK:
        out = install(web.PROFILES, blob, str(args.get("passphrase") or ""), args.get("new_name") or None)
    return out


# ---------- command line ----------

def _passphrase(confirm):
    p = os.environ.get("HANDSOFF_MOVE_PASSPHRASE")
    if p:
        return p
    import getpass
    p = getpass.getpass("Passphrase: ")
    if confirm and getpass.getpass("Same passphrase again: ") != p:
        raise SystemExit("The passphrases don't match.")
    return p


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Move one HandsOff profile to a new Mac (encrypted file).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("name")
    e.add_argument("out")
    e.add_argument("--include-passwords", action="store_true")
    i = sub.add_parser("import")
    i.add_argument("file")
    i.add_argument("--as", dest="new_name")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from paths import PROFILES
    try:
        if a.cmd == "export":
            name = str(a.name).strip().lower()
            if not NAME_RE.fullmatch(name) or name == "all":
                raise SystemExit("Choose a short profile name using letters, numbers, hyphens or underscores.")
            folder = PROFILES / name
            if not (folder / "profile.yaml").exists():
                raise SystemExit(f"No profile '{name}'.")
            secrets = None
            if a.include_passwords:
                import secret_store
                secrets = secret_store.values(name)
            Path(a.out).write_bytes(export(folder, name, _passphrase(True), secrets))
            os.chmod(a.out, 0o600)
            print(f"Wrote {a.out}" + (f" with {len(secrets)} password(s)." if secrets else ". Passwords in the keychain were not included."))
        else:
            out = install(PROFILES, Path(a.file).read_bytes(), _passphrase(False), a.new_name)
            print(f"Imported profile '{out['person']}' ({out['files']} files" + (f", {len(out['passwords'])} passwords" if out["passwords"] else "") + ").")
    except MoveError as err:
        raise SystemExit(str(err))


if __name__ == "__main__":
    main()

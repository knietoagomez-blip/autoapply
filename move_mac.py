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
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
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
        for rel in files_of(folder):
            add(rel, (folder / rel).read_bytes())
        if secrets:
            add(KEYCHAIN, json.dumps(secrets, sort_keys=True).encode("utf-8"))
        meta = json.dumps(manifest, indent=1, sort_keys=True).encode("utf-8")
        info = tarfile.TarInfo(MANIFEST)
        info.size, info.mode = len(meta), 0o600
        tar.addfile(info, io.BytesIO(meta))
    return buf.getvalue()


def export(folder, person, passphrase, secrets=None):
    return _crypt(pack(folder, person, secrets), passphrase, decrypt=False)


def _unpack(tar_bytes):
    """{relative path: bytes} and the manifest, after every check. Raises MoveError."""
    try:
        tar = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:")
        members = tar.getmembers()
    except tarfile.TarError:
        raise MoveError("Wrong passphrase, or the file is damaged.")
    with tar:
        meta = next((m for m in members if m.name == MANIFEST and m.isfile()), None)
        if meta is None:
            raise MoveError("This isn't a HandsOff move file.")
        try:
            manifest = json.loads(tar.extractfile(meta).read())
        except ValueError:
            raise MoveError("This isn't a HandsOff move file.")
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or not isinstance(manifest.get("files"), dict):
            raise MoveError("This move file was made by a different version of HandsOff.")
        out = {}
        for m in members:
            if m.name == MANIFEST:
                continue
            rel = m.name[len("data/"):] if m.name.startswith("data/") else None
            parts = Path(rel or "").parts
            if not m.isfile() or not rel or rel.startswith("/") or ".." in parts or "\\" in rel or not parts:
                raise MoveError("The file has an entry HandsOff won't unpack.")
            data = tar.extractfile(m).read()
            if manifest["files"].get(rel) != _sha(data):
                raise MoveError("The file is damaged (a check didn't match).")
            out[rel] = data
        if set(out) != set(manifest["files"]):
            raise MoveError("The file is damaged (files are missing).")
    return out, manifest


def read(blob, passphrase):
    return _unpack(_crypt(blob, passphrase, decrypt=True))


def install(profiles, blob, passphrase, new_name=None, store=None):
    """Unpack into profiles/<name>. Returns {"person", "files", "passwords"}. Nothing is left on failure."""
    files, manifest = read(blob, passphrase)
    name = str(new_name or manifest.get("person") or "").strip().lower()
    if not NAME_RE.fullmatch(name) or name == "all":
        raise MoveError("Choose a short name using letters, numbers, hyphens or underscores.")
    profiles = Path(profiles)
    dest = profiles / name
    if dest.exists():
        raise MoveError(f"A profile named {name} already exists. Import it under a new name.")
    if "profile.yaml" not in files:
        raise MoveError("The file has no profile.yaml.")
    secrets = {}
    if KEYCHAIN in files:
        try:
            secrets = json.loads(files.pop(KEYCHAIN))
        except ValueError:
            raise MoveError("The file is damaged (passwords can't be read).")
    profiles.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".import-{name}-", dir=profiles.parent))  # not listed as a person
    try:
        os.chmod(tmp, 0o700)
        for rel, data in files.items():
            p = tmp / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            os.chmod(p, 0o600)
        os.rename(tmp, dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    moved = _restore_secrets(dest, name, secrets, store) if secrets else []
    return {"person": name, "files": len(files), "passwords": moved}


def _restore_secrets(dest, name, secrets, store):
    """Keychain when there is one, else the new profile's secrets.env. Returns the key names."""
    import secret_store
    store = store or secret_store
    keys = [k for k, v in secrets.items() if isinstance(k, str) and isinstance(v, str) and v and secret_store.is_personal(k)]
    plain = [k for k in keys if not (store.available() and store.set(name, k, secrets[k]))]
    if plain:
        env = dest / "secrets.env"
        old = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
        old = [line for line in old if line.split("=", 1)[0].strip() not in plain]
        env.write_text("\n".join(old + [f"{k}={secrets[k]}" for k in plain]) + "\n", encoding="utf-8")
        os.chmod(env, 0o600)
    return keys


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
            folder = PROFILES / a.name
            if not (folder / "profile.yaml").exists():
                raise SystemExit(f"No profile '{a.name}'.")
            secrets = None
            if a.include_passwords:
                import secret_store
                secrets = secret_store.values(a.name)
            Path(a.out).write_bytes(export(folder, a.name, _passphrase(True), secrets))
            os.chmod(a.out, 0o600)
            print(f"Wrote {a.out}" + (f" with {len(secrets)} password(s)." if secrets else ". Passwords in the keychain were not included."))
        else:
            out = install(PROFILES, Path(a.file).read_bytes(), _passphrase(False), a.new_name)
            print(f"Imported profile '{out['person']}' ({out['files']} files" + (f", {len(out['passwords'])} passwords" if out["passwords"] else "") + ").")
    except MoveError as err:
        raise SystemExit(str(err))


if __name__ == "__main__":
    main()

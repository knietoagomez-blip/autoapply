#!/usr/bin/env python3
"""Sign the HandsOff source archive with the release key (Ed25519), and self-test verify-source.

  sign_source.py sign ZIP SIG       Reads HANDSOFF_SIGNING_KEY (base64 of the 32-byte seed),
                                    writes SIG (base64 signature of ZIP's bytes). Refuses a key
                                    that doesn't match release_keys/handsoff-ed25519.pub.
  sign_source.py selftest VERIFY F  Runs the built verify-source binary with a throwaway key:
                                    a good signature must pass; a changed file, another key and
                                    a broken signature must fail.

Needs the `cryptography` package; build.sh runs this in a throwaway uv env on the runner.
The private key is never written to disk.
"""
import base64
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_KEY = ROOT / "release_keys" / "handsoff-ed25519.pub"


def raw_public(private):
    return private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def load_private(text):
    try:
        seed = base64.b64decode(text.strip(), validate=True)
    except ValueError:
        raise SystemExit("HANDSOFF_SIGNING_KEY is not valid base64.")
    if len(seed) != 32:
        raise SystemExit("HANDSOFF_SIGNING_KEY must be the base64 of a 32-byte Ed25519 seed.")
    return Ed25519PrivateKey.from_private_bytes(seed)


def sign_bytes(private, data):
    return base64.b64encode(private.sign(data)).decode() + "\n"


def sign(zip_path, sig_path, public_key_file=PUBLIC_KEY):
    key_text = os.environ.get("HANDSOFF_SIGNING_KEY", "")
    if not key_text.strip():
        raise SystemExit("HANDSOFF_SIGNING_KEY is not set.")
    private = load_private(key_text)
    if not Path(public_key_file).is_file():
        raise SystemExit(f"Missing {public_key_file}. Run mac/release/make_signing_key.py and commit the .pub file.")
    expected = base64.b64decode(Path(public_key_file).read_text().strip())
    if raw_public(private) != expected:
        raise SystemExit("HANDSOFF_SIGNING_KEY doesn't match release_keys/handsoff-ed25519.pub. Nothing was signed.")
    Path(sig_path).write_text(sign_bytes(private, Path(zip_path).read_bytes()))
    print(f"Signed {zip_path}")


def selftest(verify, sample):
    """Prove the Swift verifier accepts our signatures and rejects everything else."""
    data = Path(sample).read_bytes()
    key, other = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    pub = base64.b64encode(raw_public(key)).decode()
    other_pub = base64.b64encode(raw_public(other)).decode()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        good, changed = tmp / "good.zip", tmp / "changed.zip"
        good.write_bytes(data)
        changed.write_bytes(data[:-1] + bytes([data[-1] ^ 1]) if data else b"x")
        sig, bad_sig, junk_sig = tmp / "good.sig", tmp / "bad.sig", tmp / "junk.sig"
        sig.write_text(sign_bytes(key, data))
        raw = bytearray(key.sign(data))
        raw[0] ^= 1
        bad_sig.write_text(base64.b64encode(bytes(raw)).decode())
        junk_sig.write_text("not a signature")
        cases = [
            ("good signature", [pub, good, sig], True),
            ("changed file", [pub, changed, sig], False),
            ("other key", [other_pub, good, sig], False),
            ("flipped signature bit", [pub, good, bad_sig], False),
            ("junk signature", [pub, good, junk_sig], False),
            ("missing signature", [pub, good, tmp / "none.sig"], False),
            ("junk key", ["AAAA", good, sig], False),
        ]
        for name, args, want in cases:
            code = subprocess.run([str(verify), *map(str, args)], capture_output=True).returncode
            if (code == 0) != want:
                raise SystemExit(f"verify-source self-test failed: {name} gave exit {code}.")
    print(f"verify-source self-test passed ({len(cases)} cases)")


def main(argv):
    if len(argv) == 4 and argv[1] == "sign":
        sign(argv[2], argv[3])
    elif len(argv) == 4 and argv[1] == "selftest":
        selftest(argv[2], argv[3])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv)

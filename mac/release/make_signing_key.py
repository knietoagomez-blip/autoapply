#!/usr/bin/env python3
"""Make the HandsOff release signing key. Run once, on your own Mac.

  python3 mac/release/make_signing_key.py [--force]

Prints the private key (base64 of the 32-byte Ed25519 seed) ONCE. Paste it into the autoapply
repo secret HANDSOFF_SIGNING_KEY, then close the terminal window. It is never written to disk.
Writes the public key to release_keys/handsoff-ed25519.pub; commit that file.

--force replaces an existing public key (key rotation). Apps built with the old key then refuse
new updates until the tester downloads the new app. See docs/mac-beta-distribution.md.

Needs `cryptography`. Without it:
  python3 -m venv /tmp/handsoff-key && /tmp/handsoff-key/bin/pip install cryptography
  /tmp/handsoff-key/bin/python mac/release/make_signing_key.py
"""
import base64
import sys
from pathlib import Path

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    raise SystemExit(__doc__)

PUBLIC_KEY = Path(__file__).resolve().parents[2] / "release_keys" / "handsoff-ed25519.pub"


def main(argv):
    force = "--force" in argv[1:]
    if PUBLIC_KEY.exists() and not force:
        raise SystemExit(f"{PUBLIC_KEY} already exists. Use --force only to rotate the key.")
    private = Ed25519PrivateKey.generate()
    seed = private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                 serialization.NoEncryption())
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    PUBLIC_KEY.parent.mkdir(parents=True, exist_ok=True)
    PUBLIC_KEY.write_text(base64.b64encode(public).decode() + "\n")
    print(f"Public key written to {PUBLIC_KEY}. Commit it.")
    print()
    print("Private key. Paste it into the HANDSOFF_SIGNING_KEY secret now; it is not saved anywhere:")
    print(base64.b64encode(seed).decode())


if __name__ == "__main__":
    main(sys.argv)

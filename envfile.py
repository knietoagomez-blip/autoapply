"""Loads KEY=value lines from a secrets.env file into the environment, so you don't retype exports."""
import os
from pathlib import Path


def load_secrets(path="secrets.env", skip=()):
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip("'\"")
        if k in skip:
            continue
        if k and v:  # file wins over anything exported earlier
            os.environ[k] = v

"""Loads KEY=value lines from secrets.env (same folder) into the environment, so you don't retype exports."""
import os
from pathlib import Path


def load_secrets(path="secrets.env"):
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip("'\"")
        if k.strip() and v:  # file wins over anything exported earlier
            os.environ[k.strip()] = v

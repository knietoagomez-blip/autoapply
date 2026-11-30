#!/usr/bin/env python3
"""Create the curated runtime source archive from one committed revision."""
import json
import sys
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import release_notes  # noqa: E402
EXTRA = {
    "requirements.txt", "profile.example.yaml", "firms.yaml", "firms.watchlist.yaml",
    "firm_domains.yaml", "ATS_MAP.md",
}


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: package_source.py OUTPUT.zip")
    output = sys.argv[1]
    raw = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"], text=False)
    files = [p.decode() for p in raw.split(b"\0") if p]
    selected = []
    for name in files:
        path = Path(name)
        if name in EXTRA or name.startswith("webapp/"):
            selected.append(name)
        elif len(path.parts) == 1 and path.suffix == ".py" and "test_" not in path.name:
            selected.append(name)
    if "web.py" not in selected or "profile.example.yaml" not in selected:
        raise SystemExit("The runtime source manifest is missing required app files.")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in selected:
            archive.write(ROOT / name, f"handsoff/{name}")
        # R18: inside the signed zip, so the SHA-256 and signature cover it
        archive.writestr(f"handsoff/{release_notes.FILE}",
                         json.dumps(release_notes.from_git(ROOT), indent=1) + "\n")
    print(f"Packaged {len(selected)} app files into {output}")


if __name__ == "__main__":
    main()

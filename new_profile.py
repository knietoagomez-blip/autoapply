"""Set up a new applicant folder in profiles/<name>/.

  python new_profile.py maria              # blank profile from the templates
  python new_profile.py kenny --from-root  # move the old root-folder files (profile.yaml, tracker.csv...) in

Then fill in profiles/<name>/profile.yaml and secrets.env, and drop the resume/transcript in that folder.
"""
import argparse
import os
import re
import shutil
import sys

from paths import DATA_ROOT, PERSONAL_KEYS, PROFILES, ROOT

SECRETS_TEMPLATE = """# This person's own passwords. Never share or commit this file.
# Gmail app password for THEIR inbox (Google Account > Security > 2-Step Verification > App passwords)
EMAIL_APP_PASSWORD=
# Only if the inbox differs from the email in profile.yaml / isn't Gmail:
# EMAIL_ADDRESS=
# EMAIL_IMAP_HOST=outlook.office365.com
# One password the script uses for every Workday account it creates for this person
WORKDAY_PASSWORD=
"""

# Root files that belong to one person, moved by --from-root.
PERSONAL_FILES = ["profile.yaml", "tracker.csv", "accounts.json", "browser-profile",
                  "run.log", "debug_fields.json"]


def split_root_secrets(dest):
    """Personal keys from the root secrets.env go to the person; shared keys (Apify, Firecrawl) stay."""
    src = DATA_ROOT / "secrets.env"
    if not src.exists():
        (dest / "secrets.env").write_text(SECRETS_TEMPLATE, encoding="utf-8")
        return
    keep, mine = [], []
    for line in src.read_text(encoding="utf-8").splitlines():
        k = line.split("=", 1)[0].strip().removeprefix("export ").strip()
        (mine if k in PERSONAL_KEYS else keep).append(line)
    (dest / "secrets.env").write_text("\n".join(mine) + "\n", encoding="utf-8")
    src.write_text("\n".join(keep) + "\n", encoding="utf-8")
    print(f"  moved {sum(1 for l in mine if '=' in l)} personal key(s) from secrets.env; "
          f"shared keys stay in the root secrets.env")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", help="short folder name, e.g. maria")
    ap.add_argument("--from-root", action="store_true",
                    help="move the existing root-folder files into this profile")
    a = ap.parse_args()

    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,30}", a.name) or a.name == "all":
        sys.exit("Use a short lowercase name (letters, numbers, - or _), not 'all'.")
    dest = PROFILES / a.name
    if (dest / "profile.yaml").exists():
        sys.exit(f"{dest} already exists.")
    dest.mkdir(parents=True, exist_ok=True)
    os.chmod(dest, 0o700)  # only your Mac user can open it

    if a.from_root:
        for n in PERSONAL_FILES:
            if (DATA_ROOT / n).exists():
                shutil.move(str(DATA_ROOT / n), str(dest / n))
                print(f"  moved {n}")
        for f in list(DATA_ROOT.glob("*.pdf")) + list(DATA_ROOT.glob("*.docx")) + list(DATA_ROOT.glob("*.doc")):
            shutil.move(str(f), str(dest / f.name))
            print(f"  moved {f.name}")
        split_root_secrets(dest)
    else:
        shutil.copy(ROOT / "profile.example.yaml", dest / "profile.yaml")
        (dest / "secrets.env").write_text(SECRETS_TEMPLATE, encoding="utf-8")
    if not (dest / "profile.yaml").exists():
        shutil.copy(ROOT / "profile.example.yaml", dest / "profile.yaml")
    for f in dest.glob("secrets.env"):
        os.chmod(f, 0o600)

    rel = dest.relative_to(DATA_ROOT)
    print(f"""
Created {rel}/
Next:
  1. Fill in      {rel}/profile.yaml   (open -e {rel}/profile.yaml)
  2. Passwords in {rel}/secrets.env    (their Gmail app password + a Workday password)
  3. Put their resume.pdf / transcript.pdf in {rel}/ (paths in profile.yaml are relative to it)
  4. python find_jobs.py --profile {a.name}
  5. python apply.py --profile {a.name} --yes
The first apply run opens a fresh browser for them: they sign in to LinkedIn there once.""")


if __name__ == "__main__":
    main()

"""Per-person account records. Passwords are never stored here."""
import json
import os
import re
from pathlib import Path


def read(path):
    path = Path(path)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Account records must be an object.")
    return data


def icims_key(company):
    company = str(company or "").strip().lower()
    if (not company or len(company) > 120 or "\n" in company or "\r" in company
            or not re.search(r"[A-Za-z0-9]", company)):
        raise ValueError("A company is required.")
    return "icims:" + company


def icims_accounts(path):
    return {key[6:]: value for key, value in read(path).items()
            if key.startswith("icims:") and isinstance(value, str)}


def remember_icims(path, company, email):
    """Preserve existing Workday records in the same accounts.json file."""
    path = Path(path)
    data = read(path)
    data[icims_key(company)] = str(email)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as out:
            json.dump(data, out, indent=2, sort_keys=True)
            out.write("\n")
        os.chmod(temporary, 0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def forget_icims(path, company):
    path = Path(path)
    data = read(path)
    data.pop(icims_key(company), None)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as out:
            json.dump(data, out, indent=2, sort_keys=True)
            out.write("\n")
        os.chmod(temporary, 0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def override_key(company):
    return "ICIMS_PASSWORD__" + re.sub(r"[^A-Z0-9]+", "_", company.upper()).strip("_")


def override_set(path, company):
    key = override_key(company)
    try:
        return any(line.partition("=")[0].strip() == key and line.partition("=")[2].strip()
                   for line in Path(path).read_text(encoding="utf-8").splitlines())
    except FileNotFoundError:
        return False


def save_override(path, company, value):
    key = override_key(company)
    value = str(value or "")
    if "\n" in value or "\r" in value:
        raise ValueError("Enter one line of text.")
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [line for line in lines if line.partition("=")[0].strip() != key]
    if value:
        lines.append(key + "=" + value)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def handle_get(web, name, args):
    folder = web.folder(name)
    accounts = read(folder / "accounts.json")
    icims = icims_accounts(folder / "accounts.json")
    return {"icims": [{"company": company, "email": email,
                       "override": override_set(folder / "secrets.env", company)}
                      for company, email in sorted(icims.items())],
            "workday": [{"tenant": key, "email": value} for key, value in sorted(accounts.items())
                        if not key.startswith("icims:") and isinstance(value, str)]}


def handle_post(web, name, args):
    folder = web.folder(name)
    company = str(args.get("company") or "").strip()
    icims_key(company)
    email = str(args.get("email") or "").strip()
    if not email or "\n" in email or len(email) > 254:
        raise ValueError("Enter an email address.")
    if "password" in args and ("\n" in str(args["password"]) or "\r" in str(args["password"])):
        raise ValueError("Enter one line of text.")
    remember_icims(folder / "accounts.json", company, email)
    if "password" in args:
        save_override(folder / "secrets.env", company, args["password"])
    return handle_get(web, name, {})


def handle_delete(web, name, args):
    folder = web.folder(name)
    company = str(args.get("company") or "").strip()
    icims_key(company)
    forget_icims(folder / "accounts.json", company)
    save_override(folder / "secrets.env", company, "")
    return handle_get(web, name, {})

"""Turn a 13-column scholarship CSV (the Programs sheet layout) into the Scholarships import format.

  python convert_scholarships_v5.py OLD.csv [--out NEW.csv] [--year 2027]

Writes only the new file (default OLD.scholarships.csv, never over an existing one). Nothing is imported;
check the result, then run import_scholarships.py with --dry-run.

Nothing is invented. A value the old sheet doesn't state stays blank:
  award_min / award_max  dollar amounts in "paid"; "up to $X" gives only a max
  award_type             noncash if "paid" says "not cash", fellowship if the name says fellow(s)(hip), else cash.
                         The old "type" column isn't used for this: it calls most plain scholarships fellowships.
  renewable              yes / no from "renewable" / "one-time" in "paid"
  need_based             yes when eligibility or notes ask for financial need, no when they say it isn't considered
  recommendations        the sentences of the notes that mention recommendations or letters
  last_verified          always blank: the old sheet has no such date
The old award wording, application platform, time commitment and type are kept as lines in notes.
"""
import argparse
import csv
import re
import sys
from pathlib import Path

import scholarships

OLD = ["name", "organization", "type", "url", "application_platform", "deadline", "eligibility",
       "paid", "hours_per_week", "notes", "status", "source_url", "priority"]
MONEY = re.compile(r"\$\s?(\d[\d,]*)")


def award_range(paid):
    amounts = [int(x.replace(",", "")) for x in MONEY.findall(paid)]
    if not amounts:
        return "", ""
    if re.search(r"\bup to\s+\$", paid, re.I):  # not "up to 15 awards"
        return "", str(max(amounts))
    return str(min(amounts)), str(max(amounts))


def award_type(paid, name):
    if re.search(r"\bnot cash\b|\bnon-?cash\b", paid, re.I):
        return "noncash"
    return "fellowship" if re.search(r"\bfellow(s|ship|ships)?\b", name, re.I) else "cash"


def renewable(paid):
    if re.search(r"\b(non-?renewable|not renewable|one[- ]time)\b", paid, re.I):
        return "no"
    return "yes" if re.search(r"\brenewable\b", paid, re.I) else ""


def need_based(text):
    if re.search(r"\bneed (is )?not (considered|required)\b", text, re.I):
        return "no"
    # "considered", or a bundle where each award has its own rules: not a yes or a no
    if re.search(r"\bneed (is )?considered\b|\bits own\b|\bneed-based awards\b", text, re.I):
        return ""
    return "yes" if re.search(r"\bfinancial need\b", text, re.I) else ""


def recommendations(notes):
    parts = re.split(r"(?<=[.;])\s+", notes)
    return " ".join(p.strip().rstrip(";.") + "." for p in parts if re.search(r"\brecommendations?\b|\bletters?\b", p, re.I))


def convert_row(old, year):
    notes = [old["notes"]]
    for label, value in (("Award", old["paid"]), ("Apply through", old["application_platform"]),
                         ("Time", old["hours_per_week"]), ("Listed as", old["type"])):
        if value and value.lower() != "n/a":
            notes.append(f"{label}: {value}")
    low, high = award_range(old["paid"])
    new = {c: old.get(c, "") for c in scholarships.COLUMNS}  # same-named fields carry over
    new.update(cycle_year=str(year), award_min=low, award_max=high,
               award_type=award_type(old["paid"], old["name"]), renewable=renewable(old["paid"]),
               need_based=need_based(old["eligibility"] + " . " + old["notes"]),
               recommendations=recommendations(old["notes"]), notes="\n".join(n for n in notes if n),
               last_verified="")
    return new


def convert(source, out, year):
    """Number of rows written. Raises ValueError on a wrong header or row, FileExistsError if out exists."""
    with open(source, newline="", encoding="utf-8-sig") as fh:
        lines = list(csv.reader(fh))
    header = [h.strip() for h in lines[0]] if lines else []
    if header != OLD:
        raise ValueError("Expected the 13 columns: " + ", ".join(OLD) + ". Found: " + ", ".join(header))
    rows = []
    for n, vals in enumerate(lines[1:], start=2):
        if not any(v.strip() for v in vals):
            continue
        if len(vals) != len(OLD):
            raise ValueError(f"Row {n} has {len(vals)} columns, expected {len(OLD)}. Nothing written.")
        rows.append(convert_row({c: v.strip() for c, v in zip(OLD, vals)}, year))
    with open(out, "x", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=scholarships.COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Convert a 13-column scholarship CSV to the Scholarships format.")
    ap.add_argument("file")
    ap.add_argument("--out")
    ap.add_argument("--year", type=int, default=2027, help="cycle year for every row (default 2027)")
    a = ap.parse_args(argv)
    source = Path(a.file)
    if not source.is_file():
        print(f"No such file: {source}")
        return 2
    out = Path(a.out) if a.out else source.with_name(source.stem + ".scholarships.csv")
    try:
        n = convert(source, out, a.year)
    except FileExistsError:
        print(f"{out} already exists. Nothing written, use --out with a new name.")
        return 2
    except ValueError as e:
        print(e)
        return 2
    print(f"{n} rows written to {out} (cycle year {a.year}). Check it, then import with --dry-run first.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

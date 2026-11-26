from pathlib import Path

import csvstore
import paths

COLS = csvstore.COLS


def _file(f):
    return Path(f) if f else paths.ACTIVE.tracker


def load_rows(f=None):
    return csvstore.load_rows(_file(f))


def save_rows(rows, f=None):
    csvstore.save_rows(rows, _file(f))

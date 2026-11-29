"""R13: how much disk HandsOff uses. Read only. Sizes and short labels, never paths or names."""
import os
from pathlib import Path


def size_of(path):
    """Total bytes under path. Symlinks are not followed (a link counts as itself). Errors are ignored."""
    total = 0
    stack = [str(path)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            total += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except NotADirectoryError:
            try:
                total += os.lstat(current).st_size
            except OSError:
                pass
        except OSError:
            continue
    return total


DATA_SUBS = ("profiles", "data", "logo-cache")  # person data in a dev checkout

SUPPORT_ITEMS = (
    ("versions", "App versions"),
    ("envs", "Python environments"),
    ("browsers", "Browsers"),
    ("logs", "Logs"),
)


def report(web):
    root = Path(web.DATA_ROOT)
    if root == Path(getattr(web, "ROOT", "")):  # dev checkout: the data lives next to the code, so skip venv/.git
        data = sum(size_of(root / sub) for sub in DATA_SUBS)
    else:
        data = size_of(root)
    items = [{"id": "data", "title": "Data folder", "path_label": "Data folder", "bytes": data}]
    support = os.environ.get("HANDSOFF_SUPPORT_DIR")
    if support:
        base = Path(support)
        for folder, label in SUPPORT_ITEMS:
            items.append({"id": folder, "title": label, "path_label": label,
                          "bytes": size_of(base / folder)})
    return {"items": items, "total": sum(i["bytes"] for i in items)}


def handle_get(web, name, args):
    return report(web)

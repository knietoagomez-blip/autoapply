"""R2: edit the answers / text_answers / never_answer / essays lists of profile.yaml from the Profile screen.

Edits are made to the TEXT of profile.yaml, so comments and layout survive: each list item keeps its own
lines (and the comment lines above it) unless the person changed it. Only the edited block changes;
every other line stays byte for byte. The result is saved through web.save_profile (validated, .bak kept)
and refused during a run.

Routes (webext.ROUTES): GET /api/profile/rules, POST /api/profile/rules, POST /api/profile/essays,
GET /api/profile/coverage. Never imports paths.py (web.py loads this through webext); the coverage check
runs the real rules in a child process, like web.test_question.
"""
import hashlib
import json
import re
import subprocess
import sys

import yaml

from webext import Conflict  # 409: the file changed, or a run is going

RULE_BLOCKS = ("answers", "text_answers", "never_answer")
ESSAY_BLOCK = "essays"
MAX_ITEMS = 300
MAX_TEXT = 20000
ITEM_RE = re.compile(r"(\s*)-(\s|$)")


def digest(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _q(v):
    return json.dumps(v, ensure_ascii=False)  # JSON is valid YAML, so every value reads back as typed


# ---------- reading the text of one block ----------

def _block(lines, key):
    """(start, end, chunks, tail_start) for top-level `key:` or None. chunks = [(first_line, last_line+1,
    item_line)] where first_line includes comment/blank lines above the item."""
    start = next((i for i, l in enumerate(lines) if re.match(rf"{re.escape(key)}\s*:", l)), None)
    if start is None:
        return None
    end = start + 1
    for i in range(start + 1, len(lines)):
        l = lines[i]
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        if l[0] not in " \t-":
            break
        end = i + 1
    chunks, indent, pending = [], None, start + 1
    for i in range(start + 1, end):
        l = lines[i]
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        m = ITEM_RE.match(l)
        if m and (indent is None or len(m.group(1)) == indent):
            indent = len(m.group(1)) if indent is None else indent
            if chunks:
                chunks[-1] = (chunks[-1][0], pending, chunks[-1][2])
            chunks.append((pending, None, i))
        pending = i + 1
    if chunks:
        chunks[-1] = (chunks[-1][0], end, chunks[-1][2])
    return start, end, chunks, indent if indent is not None else 2


def _load(raw):
    try:
        data = yaml.safe_load(raw) if raw.strip() else {}
    except yaml.YAMLError as e:
        raise ValueError(f"profile.yaml has a mistake. Fix it in Edit file first: {e}")
    if not isinstance(data, dict):
        raise ValueError("profile.yaml must be a list of key: value lines. Fix it in Edit file first.")
    return data


def _check_block_shape(raw, key, data):
    lines = raw.splitlines(keepends=True)
    b = _block(lines, key)
    value = data.get(key)
    if b is None:
        if value not in (None, []):
            raise ValueError(f"{key}: in profile.yaml is written in a way this screen can't edit. Use Edit file.")
        return lines, None
    start = b[0]
    inline = lines[start].split(":", 1)[1].split("#", 1)[0].strip()
    if inline and inline not in ("[]", "~", "null"):
        raise ValueError(f"{key}: in profile.yaml is written on one line. Use Edit file to put one item per line.")
    if len(b[2]) != len(value or []):
        raise ValueError(f"{key}: in profile.yaml is written in a way this screen can't edit. Use Edit file.")
    return lines, b


# ---------- what the page sees ----------

def _show(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"  # what str() gives, so the rules see the same text after an edit
    return str(v)


def view(raw):
    data = _load(raw)
    out = {"base": digest(raw)}
    for key in ("answers", "text_answers"):
        out[key] = [{"match": _show(r.get("match")), "answer": _show(r.get("answer"))}
                    if isinstance(r, dict) else {"match": "", "answer": "", "odd": True}
                    for r in (data.get(key) or [])]
    out["never_answer"] = [{"match": _show(p)} for p in (data.get("never_answer") or [])]
    out["essays"] = []
    for e in data.get("essays") or []:
        e = e if isinstance(e, dict) else {}
        kws = e.get("keywords")
        kws = [kws] if isinstance(kws, str) else kws if isinstance(kws, list) else []
        out["essays"].append({"keywords": [_show(k) for k in kws], "match": _show(e.get("match")),
                              "answer": _show(e.get("answer")), "short": _show(e.get("short"))})
    return out


# ---------- writing ----------

def _clean_rule(key, item, n):
    if not isinstance(item, dict):
        raise ValueError(f"{key} row {n}: not understood.")
    if not isinstance(item.get("match", ""), str) or not isinstance(item.get("answer", ""), (str, type(None))):
        raise ValueError(f"{key} row {n}: not understood.")
    match = (item.get("match") or "").strip()
    if not match:
        raise ValueError(f"{key} row {n}: the pattern is empty.")
    if key == "never_answer":
        return {"match": match}
    answer = str(item.get("answer") if item.get("answer") is not None else "")
    if not answer.strip():
        raise ValueError(f"{key} row {n}: the answer is empty.")
    return {"match": match, "answer": answer}


def _clean_essay(item, n):
    if not isinstance(item, dict):
        raise ValueError(f"Essay {n}: not understood.")
    kws = item.get("keywords") or []
    if isinstance(kws, str):
        kws = [k for k in (x.strip() for x in kws.split(",")) if k]
    kws = [str(k).strip() for k in kws if str(k).strip()]
    match = str(item.get("match") or "").strip()
    answer = str(item.get("answer") or "")
    short = str(item.get("short") or "")
    if not kws and not match:
        raise ValueError(f"Essay {n}: add keywords or a pattern.")
    if not answer.strip():
        raise ValueError(f"Essay {n}: the answer is empty.")
    out = {"keywords": kws} if kws else {"match": match}
    out["answer"] = answer
    if short.strip():
        out["short"] = short
    return out


def _entry(key, item, orig, indent):
    pad, sub = " " * indent, " " * (indent + 2)
    if key == "never_answer":
        return f"{pad}- {_q(item['match'])}\n"
    fields = dict(item)
    if isinstance(orig, dict):  # keys this screen doesn't edit stay
        for k, v in orig.items():
            if k not in ("match", "answer", "keywords", "short") and k not in fields:
                fields[k] = v
    parts = [f"{k}: {_q(v)}" for k, v in fields.items()]
    return f"{pad}- {parts[0]}\n" + "".join(f"{sub}{p}\n" for p in parts[1:])


def _compile(key, item, n, line):
    pats = [item["match"]] if "match" in item else []
    for p in pats:
        try:
            re.compile(p)
        except re.error as e:
            where = f" (line {line})" if line else ""
            raise ValueError(f"Not saved. {key} row {n}{where} has a broken pattern: {e}")


def rewrite(raw, key, items):
    """New profile.yaml text with `key:` replaced by `items`: [{"orig": i} (unchanged) or
    {"orig": i|None, ...fields} (edited / new)]. Everything outside the block stays byte for byte."""
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValueError("Too many rows.")
    data = _load(raw)
    old = list(data.get(key) or [])
    lines, b = _check_block_shape(raw, key, data)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    indent = b[3] if b else 2
    texts, expect, used = [], [], set()
    for n, it in enumerate(items, 1):
        if not isinstance(it, dict):
            raise ValueError(f"{key} row {n}: not understood.")
        orig = it.get("orig")
        if orig is not None and (not isinstance(orig, int) or isinstance(orig, bool) or not 0 <= orig < len(old) or orig in used):
            raise ValueError("The list changed. Reload and try again.")
        if orig is not None:
            used.add(orig)
        first, stop, at = b[2][orig] if orig is not None else (None, None, None)
        edited = orig is None or any(k != "orig" for k in it)
        if not edited:
            texts.append(("".join(lines[first:stop]), None, n))
            expect.append(old[orig])
            continue
        clean = _clean_essay(it, n) if key == ESSAY_BLOCK else _clean_rule(key, it, n)
        for v in clean.values():
            if len(str(v)) > MAX_TEXT:
                raise ValueError(f"{key} row {n} is too long.")
        prefix = "".join(lines[first:at]) if orig is not None else ""
        o = old[orig] if orig is not None else None
        entry = _entry(key, clean, o, indent)
        texts.append((prefix + entry, clean, n))
        expect.append(clean["match"] if key == "never_answer" else
                      {**({k: v for k, v in o.items() if k not in ("match", "answer", "keywords", "short")}
                          if isinstance(o, dict) else {}), **clean})
    body = "".join(t for t, _c, _n in texts)
    if b is None:
        if not items:
            return raw
        sep = "" if not lines or not lines[-1].strip() else "\n"
        new = "".join(lines) + f"{sep}{key}:\n{body}"
        head_line = len(lines) + (1 if sep else 0) + 1
    else:
        start, end = b[0], b[1]
        head = lines[start]
        inline = head.split(":", 1)[1].split("#", 1)[0].strip()
        comment = ("  #" + head.split("#", 1)[1].rstrip("\n")) if "#" in head else ""
        if items:
            head = f"{key}:{comment}\n" if inline else head
        else:
            head = head if inline else f"{key}: []{comment}\n"
        new = "".join(lines[:start]) + head + body + "".join(lines[end:])
        head_line = start + 1
    # line numbers for messages
    line = head_line + 1
    for text, clean, n in texts:
        if clean is not None:
            first_item = next((k for k, l in enumerate(text.splitlines()) if ITEM_RE.match(l)), 0)
            _compile(key, clean, n, line + first_item)
        line += text.count("\n")
    after = _load(new)
    same = all(after.get(k) == data.get(k) for k in set(after) | set(data) if k != key)
    if not same or (after.get(key) or []) != expect:
        raise ValueError("Not saved. HandsOff couldn't change profile.yaml safely. Use Edit file instead.")
    return new


def set_experience(raw, items):
    """M6: replace the `experience:` block with the imported jobs (title, company, location, from, to, current,
    description). Only for a block with no real entry yet; everything outside it stays byte for byte."""
    if not isinstance(items, list) or not items or len(items) > 12:
        raise ValueError("Pick between 1 and 12 jobs.")
    data = _load(raw)
    old = data.get("experience")
    if isinstance(old, list) and any(isinstance(e, dict) and (str(e.get("title") or "").strip() or
                                                              str(e.get("company") or "").strip()) for e in old):
        raise ValueError("Your profile already has work history.")
    lines = raw.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    b = _block(lines, "experience")
    entries, expect = [], []
    for n, it in enumerate(items, 1):
        if not isinstance(it, dict):
            raise ValueError(f"Job {n}: not understood.")
        e = {"title": str(it.get("title") or "").strip(), "company": str(it.get("company") or "").strip(),
             "location": str(it.get("location") or "").strip(), "from": str(it.get("from", it.get("start")) or "").strip(),
             "to": str(it.get("to", it.get("end")) or "").strip(), "current": bool(it.get("current") or
                                                                                 (it.get("from", it.get("start")) and not it.get("to", it.get("end")))),
             "description": str(it.get("description") or "").strip()}
        if not e["title"] and not e["company"]:
            raise ValueError(f"Job {n}: add a title or a company.")
        if any(len(str(v)) > MAX_TEXT or "\n" in str(v) for v in e.values()):
            raise ValueError(f"Job {n} is not valid.")
        entries.append(e)
    body = ""
    for e in entries:
        parts = [f"{k}: {_q(v) if isinstance(v, str) else ('true' if v else 'false')}" for k, v in e.items()]
        body += f"  - {parts[0]}\n" + "".join(f"    {p}\n" for p in parts[1:])
    if b is None:
        sep = "" if not lines or not lines[-1].strip() else "\n"
        new = "".join(lines) + f"{sep}experience:\n{body}"
    else:
        start, end = b[0], b[1]
        # keep the comment lines that sit above the first old entry out of the block: drop only entry lines
        new = "".join(lines[:start]) + "experience:\n" + body + "".join(lines[end:])
    after = _load(new)
    same = all(after.get(k) == data.get(k) for k in set(after) | set(data) if k != "experience")
    if not same or after.get("experience") != entries:
        raise ValueError("Not saved. HandsOff couldn't change profile.yaml safely. Use Edit file instead.")
    return new


# ---------- coverage: which common questions get an answer ----------

CHILD = r"""
import json, sys
import paths, answers
from workday import rules_for
p = paths.ACTIVE.load_profile()
rs = answers.guard(rules_for(p), p)
own = len(p.get("answers") or [])
out = []
for q in json.loads(sys.stdin.read()):
    r = answers.find(q, rs)
    if r is not None:
        src = r.get("source") if isinstance(r, dict) else None
        out.append({"q": q, "state": "answered", "answer": str(r["answer"]),
                    "yours": src == "profile" if src else any(x is r for x in rs[len(rs) - own:])})
    elif answers.needs_person(q, rs):
        out.append({"q": q, "state": "pauses"})
    else:
        out.append({"q": q, "state": "none"})
print(json.dumps(out))
"""


def coverage(web, name):
    import learn
    questions = list(learn.COMMON)
    r = subprocess.run([sys.executable, "-c", CHILD] + web.profile_args(name), input=json.dumps(questions),
                       capture_output=True, text=True, cwd=web.ROOT, timeout=60)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip().splitlines()
        raise ValueError(msg[-1] if msg else "The check failed.")
    rows = json.loads(r.stdout.strip().splitlines()[-1])
    for row in rows:
        if row["state"] != "answered":
            rf = learn.rule_for(row["q"], [q for q in questions if q != row["q"]])
            row["suggest"] = "(?i)" + rf["match"] if rf.get("match") else ""
    done = sum(1 for x in rows if x["state"] == "answered")
    return {"total": len(rows), "answered": done, "questions": rows}


# ---------- routes ----------

def _raw(web, name):
    f = web.folder(name) / "profile.yaml"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def _save(web, name, args, keys):
    with web.LOCK:
        if web.active(name):
            raise Conflict("A run is going for this person. Save after it ends.")
        raw = _raw(web, name)
        if str(args.get("base") or "") != digest(raw):
            raise Conflict("profile.yaml changed since this page loaded. Reload and try again.")
        new = raw
        for key in keys:
            if key in args:
                new = rewrite(new, key, args.get(key))
        if new != raw:
            web.save_profile(name, new)
    return view(_raw(web, name))


def handle_get(web, name, args):
    return view(_raw(web, name))


def handle_rules(web, name, args):
    return _save(web, name, args, RULE_BLOCKS)


def handle_essays(web, name, args):
    return _save(web, name, args, (ESSAY_BLOCK,))


def handle_coverage(web, name, args):
    return coverage(web, name)


# ---------- M5: the resumes_by_desk: block (pattern: file) ----------

MAPPING_BLOCK = "resumes_by_desk"
_MAP_LINE = re.compile(r"^\s+\S")


def _mapping_chunks(lines, start, end):
    """[(first_line, stop, key, value)] for each `  pattern: file` line in the block (comment lines above an entry
    belong to it). Raises ValueError for anything but one simple pair per line."""
    chunks, pending = [], start + 1
    for i in range(start + 1, end):
        l = lines[i]
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        try:
            pair = yaml.safe_load(l.strip())
        except yaml.YAMLError:
            pair = None
        if not isinstance(pair, dict) or len(pair) != 1 or not _MAP_LINE.match(l):
            raise ValueError(f"{MAPPING_BLOCK}: in profile.yaml is written in a way this screen can't edit. Use Edit file.")
        (k, v), = pair.items()
        chunks.append((pending, i + 1, str(k), v))
        pending = i + 1
    return chunks


def rewrite_mapping(raw, key, mapping):
    """New profile.yaml text with the top-level `key:` block (`  pattern: file` lines) replaced by `mapping` (an
    ordered {pattern: file}). A pair that is unchanged keeps its line and the comments above it byte for byte; a pair
    whose file changed keeps its comments; everything outside the block stays byte for byte. Read back and compared."""
    if not isinstance(mapping, dict) or len(mapping) > MAX_ITEMS:
        raise ValueError("Too many rows.")
    for k, v in mapping.items():
        if not isinstance(k, str) or not isinstance(v, str) or not k.strip() or not v.strip():
            raise ValueError(f"{key}: every row needs a pattern and a file name.")
        if len(k) > 500 or len(v) > 500:
            raise ValueError(f"{key}: a row is too long.")
        try:
            re.compile(k)
        except re.error as e:
            raise ValueError(f"Not saved. {key} '{k}' is a broken pattern: {e}")
    mapping = {k.strip(): v.strip() for k, v in mapping.items()}
    data = _load(raw)
    lines = raw.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    b = _block(lines, key)
    old = data.get(key)
    if b is None:
        if old not in (None, {}):
            raise ValueError(f"{key}: in profile.yaml is written in a way this screen can't edit. Use Edit file.")
        if not mapping:
            return raw
        sep = "" if not lines or not lines[-1].strip() else "\n"
        new = "".join(lines) + f"{sep}{key}:\n" + "".join(f"  {_q(k)}: {_q(v)}\n" for k, v in mapping.items())
    else:
        start, end = b[0], b[1]
        head = lines[start]
        inline = head.split(":", 1)[1].split("#", 1)[0].strip()
        if inline and inline not in ("{}", "~", "null"):
            raise ValueError(f"{key}: in profile.yaml is written on one line. Use Edit file to put one item per line.")
        chunks = {} if inline else {c[2]: c for c in _mapping_chunks(lines, start, end)}
        if not inline and len(chunks) != len(old or {}):
            raise ValueError(f"{key}: in profile.yaml is written in a way this screen can't edit. Use Edit file.")
        body = []
        for k, v in mapping.items():
            c = chunks.get(k)
            if c and c[3] == v:
                body.append("".join(lines[c[0]:c[1]]))
            else:
                prefix = "".join(lines[c[0]:c[1] - 1]) if c else ""
                body.append(prefix + f"  {_q(k)}: {_q(v)}\n")
        comment = ("  #" + head.split("#", 1)[1].rstrip("\n")) if "#" in head else ""
        if mapping:
            head = head if not inline else f"{key}:{comment}\n"
        else:
            head = f"{key}: {{}}{comment}\n"
        new = "".join(lines[:start]) + head + "".join(body) + "".join(lines[end:])
    after = _load(new)
    same = all(after.get(k) == data.get(k) for k in set(after) | set(data) if k != key)
    if not same or dict(after.get(key) or {}) != mapping or list((after.get(key) or {}).keys()) != list(mapping):
        raise ValueError("Not saved. HandsOff couldn't change profile.yaml safely. Use Edit file instead.")
    return new


def _files(folder):
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".pdf", ".doc", ".docx")
                  and not p.name.startswith(".")) if folder.is_dir() else []


def handle_resumes_get(web, name, args):
    """GET /api/profile/resumes-by-desk -> {base, rows: [{match, file}], files: [resume files in the person's folder]}."""
    raw = _raw(web, name)
    data = _load(raw)
    m = data.get(MAPPING_BLOCK)
    rows = [{"match": str(k), "file": str(v)} for k, v in m.items()] if isinstance(m, dict) else []
    return {"base": digest(raw), "rows": rows, "files": _files(web.folder(name))}


def handle_resumes_post(web, name, args):
    """POST {base, rows: [{match, file}]}: saves the block as text (comments kept). 409 during a run or when the file changed."""
    rows = args.get("rows")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("Send the rows as a list.")
    mapping = {}
    for r in rows:
        k = str(r.get("match") or "").strip()
        if k in mapping:
            raise ValueError(f"'{k}' is there twice.")
        mapping[k] = str(r.get("file") or "")
    with web.LOCK:
        if web.active(name):
            raise Conflict("A run is going for this person. Save after it ends.")
        raw = _raw(web, name)
        if str(args.get("base") or "") != digest(raw):
            raise Conflict("profile.yaml changed since this page loaded. Reload and try again.")
        mapping = {k: v for k, v in mapping.items() if k or v}
        have = set(_files(web.folder(name)))
        old = _load(raw).get(MAPPING_BLOCK)
        was = {str(k): str(v) for k, v in old.items()} if isinstance(old, dict) else {}
        for k, v in mapping.items():
            if v != was.get(k) and v not in have:
                raise ValueError(f"Pick {v or 'a resume'} from the files in your folder.")
        new = rewrite_mapping(raw, MAPPING_BLOCK, mapping)
        if new != raw:
            web.save_profile(name, new)
    return handle_resumes_get(web, name, {})


def handle_essays_export(web, name, args):
    """GET /api/essays/export: the saved essays as a file for the Chrome extension (format handsoff-essays, version 1).
    Only the essays: block; nothing else from profile.yaml."""
    from webext import Raw
    essays = [{"keywords": e["keywords"], "match": e["match"], "answer": e["answer"], "short": e["short"]}
              for e in view(_raw(web, name))["essays"] if e["answer"].strip()]
    body = json.dumps({"format": "handsoff-essays", "version": 1, "essays": essays}, ensure_ascii=False, indent=1).encode("utf-8")
    return Raw(body, "application/json; charset=utf-8", {"Content-Disposition": 'attachment; filename="handsoff-essays.json"'})

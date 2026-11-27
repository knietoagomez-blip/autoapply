"""T22: rich-text essay boxes and multi-select tag boxes. Does not import paths.py.

Rich text: editors that aren't a <textarea>: contenteditable divs (Quill .ql-editor, Draft.js, ProseMirror,
Lexical...) and editors inside an iframe (TinyMCE, CKEditor 4). They get the same answers as a textarea
(generic.rich_answer: text_answers, work history, saved essays; an essay with no saved answer is held).
Filled editors are kept.

Tags: boxes that take several values. A react-select box with is-multi gets one pick per value
(generic.fill_react_selects); a plain "type and press Enter" tag box gets each value typed + Enter.
Values come from list profile keys (skills, languages, locations_ranked, coursework) matched by label.
A box whose label matches none of them is left to the normal fillers.
"""
import re

# label -> profile key. Lists are used in order; a string is split on ; or , (or new lines).
MULTI_FIELDS = [
    (r"^\W*((technical|relevant|key|additional|software|computer) )?skills?( \(.*\))?\W*$|^\W*(select|add|list) (your |relevant )?skills", "skills"),
    (r"^\W*languages?( (spoken|you speak|proficiency))?\W*$|what languages? (do you|can you) speak", "languages"),
    (r"(preferred|desired) (office |work )?locations?|location preferences?|which (offices?|locations?|cities)", "locations_ranked"),
    (r"^\W*(relevant )?course ?work\W*$|courses (taken|completed)", "coursework"),
]


def split_values(v):
    """A profile value as a list of separate entries."""
    if v in (None, ""):
        return []
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            if isinstance(x, dict):  # languages: [{language: Spanish, level: highest}]
                x = x.get("language") or x.get("name") or ""
            x = str(x).strip()
            if x:
                out.append(x)
        return out
    return [p.strip() for p in re.split(r"[;\n]|,(?![^()]*\))", str(v)) if p.strip()]


def multi_values(label, profile):
    """(values, key) for a box that takes several values, or ([], None)."""
    lab = " ".join(str(label or "").split())
    for pat, key in MULTI_FIELDS:
        if re.search(pat, lab, re.I):
            vals = split_values((profile or {}).get(key))
            if vals:
                return vals, key
    return [], None


# ---------- rich-text editors ----------

EDITOR_SEL = '[contenteditable="true"], [contenteditable=""], [contenteditable="plaintext-only"]'

# The editor's question: aria-label, aria-labelledby, a <label for>, else the nearest label/legend/heading above it.
EDITOR_LABEL_JS = r"""el => {
  const t = n => (n && (n.innerText || n.textContent) || '').trim();
  if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
  const by = el.getAttribute('aria-labelledby');
  if (by) { const s = by.split(/\s+/).map(i => t(document.getElementById(i))).join(' ').trim(); if (s) return s; }
  if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (t(l)) return t(l); }
  let n = el;
  for (let i = 0; i < 6 && n; i++) {
    n = n.parentElement; if (!n) break;
    const cands = [...n.querySelectorAll('label, legend, h1, h2, h3, h4, h5, [class*="label" i], [class*="question" i]')]
      .filter(c => !c.contains(el) && !el.contains(c) && t(c)
        && (c.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING));
    if (cands.length) return t(cands[cands.length - 1]);
  }
  return '';
}"""

# Top-level editors only (not a nested contenteditable inside one), visible, not a tag widget.
EDITORS_JS = r"""sel => [...document.querySelectorAll(sel)].filter(el => {
  if (el.parentElement && el.parentElement.closest('[contenteditable]:not([contenteditable="false"])')) return false;
  if (el.closest('[class*="tagify" i], [class*="tags-input" i], [class*="ReactTags" i]')) return false;
  const r = el.getBoundingClientRect(); return r.width > 30 && r.height > 15;
}).map((el, i) => { el.setAttribute('data-aa-rich', String(i)); return i; })"""

EMPTY_JS = r"""el => !(el.innerText || '').trim() || el.classList.contains('ql-blank')"""
NEAR_JS = r"""el => { let n = el, best = el;  // "0/500 characters" counters next to the box, not the next question
  for (let i = 0; i < 3 && n.parentElement; i++) { n = n.parentElement;
    if ([...n.querySelectorAll('[contenteditable], input, textarea, select, iframe')].some(o => o !== el && !el.contains(o) && !o.contains(el))) break;
    best = n; }
  return (best.innerText || '').slice(0, 400); }"""


def _type(page, el, text):
    """Click into the editor and type paragraph by paragraph (editors listen to key/input events)."""
    el.click()
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    for i, p in enumerate(paras):
        if i:
            page.keyboard.press("Enter")
        page.keyboard.insert_text(p)
    page.wait_for_timeout(150)
    if not el.evaluate("el => (el.innerText || '').trim()"):  # editor ignored the keystrokes: set it directly
        el.evaluate("""(el, t) => { el.innerText = t; el.dispatchEvent(new InputEvent('input', {bubbles: true})); }""", text)


def fill_rich(page, answer):
    """Fill empty rich-text editors on the page and in editor iframes. answer(label, near) -> text or None.
    Returns the labels filled."""
    filled = []
    try:
        idx = page.evaluate(EDITORS_JS, EDITOR_SEL)
    except Exception:
        idx = []
    for i in idx:
        try:
            el = page.locator(f'[data-aa-rich="{i}"]').first
            if not el.is_visible() or not el.evaluate(EMPTY_JS):
                continue
            label = " ".join(el.evaluate(EDITOR_LABEL_JS).split())
            text = answer(label, el.evaluate(NEAR_JS))
            if text:
                _type(page, el, text)
                filled.append(label)
        except Exception:
            pass
    for fr in _editor_frames(page):
        try:
            body = fr.locator("body").first
            if not body.evaluate(EMPTY_JS):
                continue
            host = fr.frame_element()
            label = " ".join((host.evaluate(EDITOR_LABEL_JS) or host.get_attribute("title") or "").split())
            label = re.sub(r"^rich text area\.?\s*|\.?\s*press alt.*$", "", label, flags=re.I).strip() or label
            text = answer(label, host.evaluate(NEAR_JS))
            if text:
                host.scroll_into_view_if_needed(timeout=2000)
                _type(page, body, text)
                filled.append(label)
        except Exception:
            pass
    return filled


def _editor_frames(page):
    """Child frames whose body is an editor (TinyMCE, CKEditor 4)."""
    out = []
    main = getattr(page, "main_frame", None)
    for fr in getattr(page, "frames", []) or []:
        if fr is main:
            continue
        try:
            if fr.evaluate("() => !!document.body && document.body.isContentEditable"):
                out.append(fr)
        except Exception:
            pass
    return out


# ---------- "type and press Enter" tag boxes ----------

TAG_INPUTS_JS = r"""() => { const TAGBOX = /(^|[\s_-])(tags?|chips?|tokens?)([\s_-]|$)|tagify|tagsinput|ReactTags/i;
  return [...document.querySelectorAll('input:not([type]), input[type="text"], input[type="search"], [contenteditable][class*="tagify__input"]')].filter(el => {
  if (el.getAttribute('role') === 'combobox' && el.closest('[class*="__control"], [class*="-control"]')) return false;  // react-select
  const r = el.getBoundingClientRect(); if (r.width < 5 || r.height < 5) return false;
  let box = null, n = el;  // a tag widget class within 3 levels ("tags-input", "chip-list"), not "stage" / "heritage"
  for (let i = 0; i < 3 && n && !box; i++) { n = n.parentElement;
    if (n && TAGBOX.test(typeof n.className === 'string' ? n.className : '')) box = n; }
  const hint = ((el.getAttribute('placeholder') || '') + ' ' + (el.getAttribute('aria-describedby') ?
      [...el.getAttribute('aria-describedby').split(/\s+/)].map(i => (document.getElementById(i) || {}).innerText || '').join(' ') : ''));
  return !!box || /press enter|hit enter|separate(d)? (each |them |values )?(with|by) (a )?(comma|enter)|add (a |another )?tag/i.test(hint);
}).map((el, i) => { el.setAttribute('data-aa-tags', String(i)); return i; }); }"""

CHIP_TEXT_JS = r"""el => { const p = el.parentElement; return p ? (p.innerText || '') : ''; }"""


def fill_tag_inputs(page, profile, label_js):
    """Type each value + Enter into tag boxes whose label matches MULTI_FIELDS and that hold no tags yet."""
    try:
        idx = page.evaluate(TAG_INPUTS_JS)
    except Exception:
        idx = []
    done = []
    for i in idx:
        try:
            el = page.locator(f'[data-aa-tags="{i}"]').first
            if not el.is_visible():
                continue
            label = " ".join((el.evaluate(label_js) or el.evaluate(EDITOR_LABEL_JS) or "").split())
            values, key = multi_values(label, profile)
            if not values:
                continue
            have = el.evaluate(CHIP_TEXT_JS).casefold()
            if any(v.casefold() in have for v in values):
                continue  # already has her tags (or some of them): keep
            for v in values:
                el.click()
                el.fill(v) if el.evaluate("el => el.tagName") == "INPUT" else page.keyboard.insert_text(v)
                page.keyboard.press("Enter")
                page.wait_for_timeout(200)
                left = el.input_value() if el.evaluate("el => el.tagName") == "INPUT" else ""
                if left.strip():  # Enter didn't make a tag: try a comma
                    page.keyboard.press(",")
                    page.wait_for_timeout(200)
                if v.casefold() not in el.evaluate(CHIP_TEXT_JS).casefold():
                    print(f"  tag box '{label[:60]}' didn't take '{v}', left the rest for you")
                    break
            done.append(key)
        except Exception:
            pass
    return done

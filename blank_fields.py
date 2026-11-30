"""Required fields that are still blank on a page, with each question's full text, for "What's empty?".

Read from the page when the run stops (debug_fields.json "blank_required"). Only reads, never fills.
Required = required / aria-required on the box or its group, or a "*" ending the question.
"""

_JS = r"""() => {
  const labelOf = __LABEL__;
  const clean = x => (x || '').replace(/\s+/g, ' ').trim();
  const shown = e => e.getClientRects().length > 0;
  const starred = x => /[*✱]\s*$|^\s*[*✱]|\(required\)\s*$/i.test(x);
  const out = [], seen = new Set(), groups = new Set();
  const add = (question, kind, options) => {
    question = clean(question).slice(0, 1000);
    if (!question || seen.has(kind + '|' + question)) return;
    seen.add(kind + '|' + question);
    out.push({question, kind, options: options || []});
  };
  const flagged = e => !!e && (e.required || e.getAttribute('aria-required') === 'true');
  document.querySelectorAll('input, select, textarea').forEach(el => {
    const type = (el.type || '').toLowerCase();
    if (['hidden', 'file', 'button', 'submit', 'reset', 'image', 'password'].includes(type)) return;
    if (el.disabled || el.getAttribute('aria-hidden') === 'true') return;  // helper inputs
    if (type === 'radio' || type === 'checkbox') {  // styled ones are often invisible themselves
      const box = el.closest('fieldset, [role="radiogroup"], [role="group"]');
      const peers = box ? [...box.querySelectorAll(`input[type=${type}]`)]
        : el.name ? [...document.getElementsByName(el.name)] : [el];
      const key = box || el.name || el;
      if (groups.has(key)) return;
      groups.add(key);
      const wrap = box || el.parentElement;
      if (!wrap || !shown(wrap) || peers.some(p => p.checked)) return;
      const legend = box && (box.querySelector('legend') ||
        document.getElementById((box.getAttribute('aria-labelledby') || '').split(' ')[0]));
      const question = clean(legend ? legend.innerText : box && box.getAttribute('aria-label') || labelOf(el));
      if (peers.some(flagged) || flagged(box) || starred(question))
        add(question, type, peers.map(p => clean(p.labels && p.labels[0] ? p.labels[0].innerText : p.value)).slice(0, 15));
      return;
    }
    if (!shown(el)) return;
    const question = clean(labelOf(el));
    const react = el.getAttribute('role') === 'combobox' && el.closest('[class*="__control"], [class*="-control"]');
    let required = flagged(el) || starred(question), kind = el.tagName === 'SELECT' ? 'dropdown' : 'text';
    if (react) {
      kind = 'dropdown';
      if (react.querySelector('[class*="single-value"], [class*="singleValue"], [class*="multi-value"], [class*="multiValue"]')) return;
      const whole = react.parentElement;  // older react-select marks it on a hidden input beside the control
      required = required || !!(whole && whole.querySelector(':scope > input[required]'));
    } else if (el.tagName === 'SELECT') {
      const text = el.options[el.selectedIndex] ? el.options[el.selectedIndex].text : '';
      if (el.value && !/^[\s\-‒-―]*(please (select|choose).*|select.*|choose.*|make a (selection|choice).*|--.*)?\s*$/i.test(text)) return;
    } else if (clean(el.value)) return;
    if (required) add(question, kind, el.tagName === 'SELECT' ? [...el.options].slice(0, 15).map(o => clean(o.text)) : []);
  });
  // button dropdowns (Workday: "Select One")
  document.querySelectorAll('button[aria-haspopup="listbox"]').forEach(b => {
    if (!shown(b) || !/^(select one)?$/i.test(clean(b.innerText))) return;
    const field = b.closest('[data-automation-id^="formField"], fieldset') || b.parentElement;
    const label = field && field.querySelector('legend, label');
    const question = clean(label ? label.innerText : b.getAttribute('aria-label'));
    if (flagged(b) || starred(question) || /\brequired\b/i.test(b.getAttribute('aria-label') || '')) add(question, 'dropdown');
  });
  return out;
}"""


def find(page, label_js):
    """[{question, kind, options}], or [] when the page can't be read (never breaks a pause)."""
    try:
        return page.evaluate(_JS.replace("__LABEL__", label_js))
    except Exception:
        return []

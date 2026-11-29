"""R20: GET /api/queue. The review queue's list for the page: filled_fields/index.json in the person's folder
(written by filled.save_tab during a queue run). Missing or unreadable file = no items. Read only."""
import json


def handle_get(web, name, args):
    f = web.folder(name) / "filled_fields" / "index.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": []}
    if not isinstance(data, list):
        return {"items": []}
    items = []
    for r in data:
        if isinstance(r, dict) and isinstance(r.get("n"), int) and not isinstance(r.get("n"), bool):
            items.append({k: (r.get(k) if k == "n" else str(r.get(k) or "")) for k in ("n", "firm", "title", "state", "url")})
    return {"items": items}

"""Read-only ATS structural canary. It never interacts with page controls."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
import yaml
from urllib.robotparser import RobotFileParser

ROOT = Path(__file__).resolve().parent
TARGETS = ROOT / "canary_targets.yaml"
FIXTURES = ROOT / "tests" / "fixtures" / "canary"
USER_AGENT = "HandsOffATScanary/1.0 (+https://github.com/knietoagomez-blip/autoapply)"
TIMEOUT = 15
HOST_DELAY = 3.0
_SELECTOR_CLASS = re.compile(r"(?:^app$|app-loading|upload|field|input|select|dropdown|combobox|control|form|application|apply|posting|job|search|candidate|submit)", re.I)


class StructuralParser(HTMLParser):
    """Extract form structure without retaining values or executing page content."""
    FIELD_TAGS = {"input", "select", "textarea"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fields = []
        self.controls = []
        self.shell_classes = set()
        self._control_stack = []
        self.labels = []
        self.ancestors = []
        self._active = None

    @staticmethod
    def _attrs(attrs):
        return {str(k).lower(): (v or "") for k, v in attrs}

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = self._attrs(attrs)
        classes = sorted(set(a.get("class", "").split()))
        if tag in ("main", "header", "section", "form", "button", "input", "select", "textarea", "div"):
            self.shell_classes.update(c for c in classes if _SELECTOR_CLASS.search(c))
        if tag in ("button", "a"):
            self._control_stack.append({"tag": tag, "type": a.get("type", ""),
                                       "label": " ".join((a.get("aria-label") or a.get("title") or "").split()),
                                       "href": a.get("href", ""),
                                       "classes": sorted(c for c in classes if _SELECTOR_CLASS.search(c)),
                                       "_text": ""})
        if tag == "label":
            self._active = {"for": a.get("for", ""), "text": ""}
        if tag in self.FIELD_TAGS:
            node_classes = sorted(set(a.get("class", "").split()))
            classes = set(node_classes)
            for _tag, ancestor_classes in self.ancestors[-3:]:
                classes.update(c for c in ancestor_classes if _SELECTOR_CLASS.search(c))
            field = {
                "tag": tag,
                "type": (a.get("type", "text") if tag == "input" else tag).lower(),
                "required": "required" in a or a.get("aria-required", "").lower() == "true",
                "label": "",
                "classes": sorted(c for c in classes if _SELECTOR_CLASS.search(c)),
                "_id": a.get("id", ""),
                "_wrapped_label": self._active,
            }
            field["label"] = " ".join((a.get("aria-label") or a.get("placeholder") or "").split())
            self.fields.append(field)
        if tag not in ("input", "textarea", "select", "br", "img", "meta", "link", "hr"):
            self.ancestors.append((tag, classes if tag in ("div", "fieldset", "section", "label", "form") else []))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("button", "a") and self._control_stack:
            control = self._control_stack.pop()
            if not control["label"]:
                control["label"] = " ".join(control.pop("_text").split())
            else:
                control.pop("_text", None)
            context = (control["href"] + " " + control["label"]).lower()
            if tag == "button" or "apply" in context or "job" in context or "search" in context:
                self.controls.append(control)
        if tag == "label" and self._active is not None:
            text = " ".join(self._active["text"].split())
            self.labels.append((self._active["for"], text))
            self._active = None
        if tag not in ("input", "textarea", "select", "br", "img", "meta", "link", "hr"):
            while self.ancestors:
                popped = self.ancestors.pop()
                if popped[0] == tag:
                    break
                if popped[0] == "__depth__":
                    continue

    def handle_data(self, data):
        if self._active is not None:
            self._active["text"] += data
        for control in self._control_stack:
            control["_text"] += data

    def signature(self):
        by_for = {key: text for key, text in self.labels if key and text}
        # Field order is ignored to avoid layout noise. IDs are used only to resolve labels,
        # never included in the structural baseline.
        for field in self.fields:
            wrapped = field.pop("_wrapped_label", None)
            field_id = field.pop("_id", "")
            if not field["label"]:
                field["label"] = (wrapped or {}).get("text", "") or by_for.get(field_id, "")
        fields = sorted(self.fields, key=lambda x: (x["tag"], x["type"], x["label"], x["required"], x["classes"]))
        controls = sorted(self.controls, key=lambda x: (x["tag"], x["label"], x["href"], x["classes"]))
        return {"fields": fields, "controls": controls, "shell_classes": sorted(self.shell_classes)}


def signature(html: str) -> dict:
    parser = StructuralParser()
    parser.feed(html)
    parser.close()
    return parser.signature()


def _load_targets(path=TARGETS):
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    targets = data.get("targets", [])
    if not isinstance(targets, list):
        raise ValueError("canary targets must be a list")
    seen = set()
    for item in targets:
        if set(item) != {"ats", "id", "url"} or item["ats"] not in {"greenhouse", "lever", "phenom", "oracle", "icims"}:
            raise ValueError(f"invalid target: {item!r}")
        parsed = urlparse(item["url"])
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError(f"target must be an absolute HTTPS URL: {item['url']}")
        if item["id"] in seen:
            raise ValueError(f"duplicate target id: {item['id']}")
        seen.add(item["id"])
    counts = defaultdict(int)
    for item in targets:
        counts[item["ats"]] += 1
    missing = {name for name in ("greenhouse", "lever", "phenom", "oracle", "icims") if counts[name] < 2}
    if missing:
        raise ValueError("need at least two targets for: " + ", ".join(sorted(missing)))
    return targets


class PolicyBlocked(RuntimeError):
    pass


def collect(targets=None, session=None, sleep=time.sleep, now=time.monotonic):
    """Fetch target signatures. Check robots before each host and pace every request."""
    targets = _load_targets() if targets is None else targets
    session = session or requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    last_request = {}
    robots = {}

    def request(url):
        host = (urlparse(url).hostname or "").lower()
        if host in last_request:
            wait = HOST_DELAY - (now() - last_request[host])
            if wait > 0:
                sleep(wait)
        last_request[host] = now()
        return session.get(url, timeout=TIMEOUT, allow_redirects=False)

    def policy_for(host):
        if host in robots:
            return robots[host]
        url = f"https://{host}/robots.txt"
        for _ in range(4):
            response = request(url)
            if response.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, response.headers.get("Location", ""))
                if urlparse(url).scheme != "https":
                    raise PolicyBlocked(f"robots.txt for {host} redirects away from HTTPS")
                continue
            if response.status_code in (404, 410):
                rp = RobotFileParser(url)
                rp.parse([])
                robots[host] = rp
                return rp
            response.raise_for_status()
            rp = RobotFileParser(url)
            rp.parse(response.text.splitlines())
            robots[host] = rp
            return rp
        raise PolicyBlocked(f"too many robots.txt redirects for {host}")

    def get_page(url):
        current = url
        for _ in range(6):
            host = (urlparse(current).hostname or "").lower()
            if urlparse(current).scheme != "https" or not host:
                raise PolicyBlocked(f"refusing non-HTTPS target {current}")
            if not policy_for(host).can_fetch(USER_AGENT, current):
                raise PolicyBlocked(f"disallowed by robots.txt: {current}")
            response = request(current)
            if response.status_code in (301, 302, 303, 307, 308):
                current = urljoin(current, response.headers.get("Location", ""))
                continue
            response.raise_for_status()
            return response
        raise PolicyBlocked(f"too many redirects for {url}")

    results, errors = {}, []
    for target in targets:
        try:
            response = get_page(target["url"])
            if "text/html" not in response.headers.get("content-type", "").lower():
                errors.append(f"{target['id']}: not an HTML response")
                continue
            results[target["id"]] = {"ats": target["ats"], "url": target["url"], "signature": signature(response.text)}
        except (requests.RequestException, PolicyBlocked) as exc:
            errors.append(f"{target['id']}: fetch/policy failure ({exc})")
    return results, errors


def load_baseline(path=FIXTURES):
    result = {}
    for name in ("greenhouse", "lever", "phenom", "oracle", "icims"):
        file = Path(path) / f"{name}.json"
        result.update(json.loads(file.read_text(encoding="utf-8")))
    return result


def compare(current, baseline):
    drift = []
    for target_id, actual in sorted(current.items()):
        expected = baseline.get(target_id)
        if expected is None:
            drift.append({"target": target_id, "kind": "new target", "before": None, "after": actual})
        elif expected != actual:
            drift.append({"target": target_id, "kind": "structure changed", "before": expected, "after": actual})
    return drift


def _signature_diff(before, after, limit=30):
    before, after = (before or {}).get("signature", {}), (after or {}).get("signature", {})
    lines = []
    for group in ("fields", "controls", "shell_classes"):
        left, right = before.get(group, []), after.get(group, [])
        if group == "shell_classes":
            left, right = sorted(set(left)), sorted(set(right))
        else:
            left, right = [json.dumps(x, sort_keys=True) for x in left], [json.dumps(x, sort_keys=True) for x in right]
            left, right = sorted(left), sorted(right)
        removed, added = [], []
        remaining = list(right)
        for item in left:
            if item in remaining:
                remaining.remove(item)
            else:
                removed.append(item)
        remaining = list(left)
        for item in right:
            if item in remaining:
                remaining.remove(item)
            else:
                added.append(item)
        if removed or added:
            lines.append(f"{group}: {len(added)} added, {len(removed)} removed")
            lines += [f"+ {item}" for item in added[:limit]]
            lines += [f"- {item}" for item in removed[:limit]]
            if len(added) + len(removed) > limit * 2:
                lines.append("... remaining changes omitted")
    return lines or ["The target's stored signature changed."]


def issue_body(drift, errors):
    lines = ["The scheduled ATS canary found structural changes on public career pages. It used public GET requests only and did not interact with forms.", ""]
    for item in drift:
        old, new = item.get("before"), item.get("after")
        url = (new or old or {}).get("url", "unknown")
        lines += [f"### {item['target']}: {item['kind']}", f"Page: {url}", "```diff"]
        if old and new:
            lines.extend(_signature_diff(old, new))
        else:
            lines.append("+ target is new" if new else "- target is no longer configured")
        lines += ["```", ""]
    if errors:
        lines += ["### Fetch/access notes", *[f"- {e}" for e in errors], ""]
    lines.append("This report is a prompt for human review. It does not indicate that a page is safe or supported for automated applications.")
    return "\n".join(lines)


def upsert_issue(body, token, repository, session=None):
    """Create/update the sole open issue carrying the ats-drift label."""
    if not token:
        raise ValueError("GITHUB_TOKEN is required to report drift")
    session = session or requests.Session()
    session.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": USER_AGENT})
    base = f"https://api.github.com/repos/{repository}"
    labels = session.get(f"{base}/labels/ats-drift", timeout=TIMEOUT)
    if labels.status_code == 404:
        created = session.post(f"{base}/labels", json={"name": "ats-drift", "color": "d876e3",
                                                        "description": "ATS canary structural drift"}, timeout=TIMEOUT)
        if created.status_code not in (201, 422):
            created.raise_for_status()
    else:
        labels.raise_for_status()
    found = session.get(f"{base}/issues", params={"state": "open", "labels": "ats-drift", "per_page": 100}, timeout=TIMEOUT)
    found.raise_for_status()
    title = "[ATS canary] Structural drift detected"
    issue = next((x for x in found.json() if "pull_request" not in x and x.get("title") == title), None)
    if issue:
        response = session.patch(issue["url"], json={"body": body}, timeout=TIMEOUT)
        response.raise_for_status()
        return response.json()["html_url"]
    response = session.post(f"{base}/issues", json={"title": title, "body": body, "labels": ["ats-drift"]}, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()["html_url"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-fixtures", action="store_true", help="refresh checked-in baselines from the configured public pages")
    args = parser.parse_args(argv)
    current, errors = collect()
    if errors:
        print("Canary fetch notes:\n" + "\n".join(errors), file=sys.stderr)
    if args.refresh_fixtures:
        missing = set(target["id"] for target in _load_targets()) - set(current)
        if missing:
            print("Not refreshing incomplete baseline; unavailable targets: " + ", ".join(sorted(missing)), file=sys.stderr)
            return 1
        by_ats = defaultdict(dict)
        for target_id, result in current.items():
            by_ats[result["ats"]][target_id] = {"url": result["url"], "signature": result["signature"]}
        for ats_name, items in by_ats.items():
            (FIXTURES / f"{ats_name}.json").write_text(json.dumps(items, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return 0
    baseline = load_baseline()
    current = {key: {"url": value["url"], "signature": value["signature"]} for key, value in current.items()}
    drift = compare(current, baseline)
    if drift:
        url = upsert_issue(issue_body(drift, errors), os.environ.get("GITHUB_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", ""))
        print(f"Reported structural drift: {url}")
    else:
        print(f"No structural drift detected across {len(current)} ATS pages.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())

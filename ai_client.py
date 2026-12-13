"""M0: the one place HandsOff talks to Claude (drafts only: the person reads and edits them, nothing is sent or filled).

Uses the person's own ANTHROPIC_API_KEY (env, then the shared root secrets.env, then the person's secrets.env).
Rule for callers: send only the named fields the draft needs (firm, role, a few profile values), never
profile.yaml as a whole, and never anything from secrets.env, accounts.json or resumes.

Model claude-sonnet-5-5, effort medium, no temperature (Sonnet 5.5 rejects non-default sampling), and the
server-side refusal fallback (beta server-side-fallback-2026-07-01, fallbacks="default").
HANDSOFF_NO_AI=1 returns a fixed fake text so tests never reach the network. `use_transport(fn)` swaps
the request function: fn(**request) -> response with .stop_reason and .content blocks.
Never imports paths.py.
"""
import os
from pathlib import Path

MODEL = "claude-sonnet-5-5"
BETA = "server-side-fallback-2026-07-01"
NO_KEY = "AI drafts need an Anthropic API key. Add it in Settings > Keys."
FAKE_TEXT = "This is a sample AI draft."
_transport = None


def use_transport(fake):
    """Tests: replace the network call with fake(**request). None puts the real one back."""
    global _transport
    _transport = fake


def _from_file(path, key):
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    value = ""
    for line in lines:
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            if k.strip().removeprefix("export ").strip() == key:
                value = v.strip().strip("'\"") or value
    return value


def api_key(web, name):
    """The key, or "" when none is set."""
    env = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if env:
        return env
    files = [Path(web.DATA_ROOT) / "secrets.env"]
    try:
        files.append(Path(web.folder(name)) / "secrets.env")
    except KeyError:
        pass
    value = ""
    for f in files:  # the person's own file is read last and wins
        value = _from_file(f, "ANTHROPIC_API_KEY") or value
    return value


def available(web, name):
    return os.environ.get("HANDSOFF_NO_AI") == "1" or bool(api_key(web, name))


def clean(text):
    return str(text or "").replace(" — ", ", ").replace("—", ", ")


def complete(web, name, system, user, max_tokens=1500):
    """One draft as plain text. ValueError (with a plain message) when no key; RuntimeError on a refusal."""
    if os.environ.get("HANDSOFF_NO_AI") == "1" and _transport is None:
        return FAKE_TEXT
    key = api_key(web, name)
    if not key and _transport is None:
        raise ValueError(NO_KEY)
    request = {
        "model": MODEL,
        "max_tokens": int(max_tokens),
        "system": str(system),
        "messages": [{"role": "user", "content": str(user)}],
        "output_config": {"effort": "medium"},
        "betas": [BETA],
        "fallbacks": "default",
    }
    if _transport is not None:
        resp = _transport(**request)
    else:
        import anthropic
        client = anthropic.Anthropic(api_key=key, max_retries=1, timeout=90.0)
        try:
            resp = client.beta.messages.create(**request)
        except anthropic.APIConnectionError as e:
            raise RuntimeError("Couldn't reach Claude. Check your connection and try again.") from e
        except anthropic.AuthenticationError as e:
            raise ValueError("Anthropic rejected the key. Check it in Settings > Keys.") from e
        except anthropic.RateLimitError as e:
            raise RuntimeError("Anthropic says too many requests right now. Try again in a minute.") from e
        except anthropic.APIStatusError as e:
            raise RuntimeError(f"Claude answered with an error ({e.status_code}).") from e
    if getattr(resp, "stop_reason", None) == "refusal":
        raise RuntimeError("Claude declined to write this draft. Write it yourself or change the request.")
    text = "".join(getattr(b, "text", "") or "" for b in (getattr(resp, "content", None) or [])
                   if getattr(b, "type", "") == "text").strip()
    if not text:
        raise RuntimeError("Claude sent back no text. Try again.")
    return clean(text)

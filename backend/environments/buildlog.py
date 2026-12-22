"""
Live build log for an environment's current or latest deploy. The engine (in the
worker) appends lines; the API (in the web process) reads them, so they travel
through the shared cache. Kept for a day, capped, and secrets are masked.
"""

import re
import time

from django.core.cache import cache

TTL_SECONDS = 24 * 3600
MAX_LINES = 3000
_SECRET = re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key|authorization)\s*[=:]\s*)\S+")


def _key(environment_id) -> str:
    return f"buildlog:{environment_id}"


def mask(line: str) -> str:
    return _SECRET.sub(r"\1***", line)


def reset(environment_id) -> None:
    cache.set(_key(environment_id), {"lines": [], "done": False, "ok": None, "started": time.time()}, TTL_SECONDS)


def append(environment_id, text: str) -> None:
    state = cache.get(_key(environment_id)) or {"lines": [], "done": False, "ok": None, "started": time.time()}
    for raw in str(text).splitlines():
        state["lines"].append(mask(raw.rstrip())[:500])
    del state["lines"][:-MAX_LINES]
    cache.set(_key(environment_id), state, TTL_SECONDS)


def finish(environment_id, ok: bool) -> None:
    state = cache.get(_key(environment_id))
    if state:
        state["done"], state["ok"] = True, ok
        cache.set(_key(environment_id), state, TTL_SECONDS)


def read(environment_id, offset: int = 0) -> dict:
    state = cache.get(_key(environment_id))
    if not state:
        return {"lines": [], "next_offset": 0, "done": True, "ok": None, "active": False}
    offset = max(0, min(offset, len(state["lines"])))
    return {"lines": state["lines"][offset:], "next_offset": len(state["lines"]), "done": state["done"], "ok": state["ok"], "active": not state["done"]}

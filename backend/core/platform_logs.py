"""The platform's own recent log lines (web, workers, scheduler, shell), for the staff console.

Every process also writes to its normal output, as before. On top of that the newest lines go to a capped list in Valkey, which all containers share:
no extra volume, no file to rotate, and it can never fill a disk. Passwords and tokens are blanked before a line leaves the process."""

import json
import logging
import os
import re
import time

from django.conf import settings

KEY, KEEP = "runcify:platform-logs", 5000
_SECRET = re.compile(
    r"(?i)((?:password|passwd|secret|token|api[_-]?key|authorization|access[_-]?key|private[_-]?key|credential|cookie)[\"']?\s*[=:]\s*[\"']?(?:bearer |basic |token )?)[^\s\"',;&}]{3,}"
)
_IN_URL = re.compile(r"(://[^/\s:@]*:)[^@/\s]+@")
_KNOWN = re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk_(?:live|test)_[A-Za-z0-9]{10,}|whsec_[A-Za-z0-9]{10,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+|AKIA[A-Z0-9]{16})")
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)


def redact(text: str) -> str:
    text = _PEM.sub("[private key]", text)
    text = _IN_URL.sub(r"\1***@", text)
    text = _KNOWN.sub("***", text)
    return _SECRET.sub(r"\1***", text)


def _client():
    import redis

    return redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_timeout=1, socket_connect_timeout=1)


class SharedHandler(logging.Handler):
    """Never raises and never blocks for long: when Valkey is away it stays quiet for a minute before it tries again."""

    def __init__(self, level=logging.INFO):
        super().__init__(level)
        self._redis, self._quiet_until = None, 0.0

    def emit(self, record):
        if time.monotonic() < self._quiet_until:
            return
        try:
            line = json.dumps({"t": record.created, "process": os.environ.get("RUNCIFY_PROCESS", "app"), "level": record.levelname.lower(), "logger": record.name, "text": redact(self.format(record))[:4000]})
            self._redis = self._redis or _client()
            pipe = self._redis.pipeline(transaction=False)
            pipe.lpush(KEY, line)
            pipe.ltrim(KEY, 0, KEEP - 1)
            pipe.execute()
        except Exception:  # noqa: BLE001
            self._redis, self._quiet_until = None, time.monotonic() + 60


def attach(logger=None, **_kw):
    """Celery sets its own loggers up when it starts, so it is told here to add ours (core/apps.py)."""
    logger = logger or logging.getLogger()
    if settings.PLATFORM_LOGS and not any(isinstance(h, SharedHandler) for h in logger.handlers):
        logger.addHandler(SharedHandler())


def read(process: str = "", level: str = "", q: str = "", limit: int = 300) -> list[dict]:
    wanted = {"error": {"error", "critical"}, "warning": {"warning", "error", "critical"}}.get(level)
    out = []
    for raw in _client().lrange(KEY, 0, KEEP - 1):
        line = json.loads(raw)
        if (process and line["process"] != process) or (wanted and line["level"] not in wanted) or (q and q.lower() not in (line["text"] + line["logger"]).lower()):
            continue
        out.append(line)
        if len(out) >= limit:
            break
    return out

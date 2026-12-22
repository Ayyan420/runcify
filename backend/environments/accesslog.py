"""Reads Traefik's JSON access log into per-environment request stats.

Turn it on by starting Traefik with `--accesslog=true --accesslog.format=json
--accesslog.filepath=/logs/access.log`, share that folder with the worker and set
TRAEFIK_ACCESS_LOG to the path. Without it nothing here runs and the numbers stay 0.
"""

import json
import logging
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone as dt_timezone

from celery import shared_task
from django.conf import settings
from django.db.models import F
from django.utils import timezone

from environments.models import Domain, LogCursor, RequestStat, RouteStat

log = logging.getLogger(__name__)
MAX_BYTES_PER_RUN = 64 * 1024 * 1024
MAX_PATHS_PER_ENV_HOUR = 200
KEEP_DAYS = 14
_ID = re.compile(r"^(\d+|[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}|[0-9a-fA-F]{16,})$")


def normalise_path(raw: str) -> str:
    """Drops the query string and folds ids, so /users/42 and /users/43 are one route."""
    path = (raw or "/").split("?", 1)[0] or "/"
    parts = [":id" if _ID.match(p) else p for p in path.split("/")]
    return "/".join(parts)[:120]


def _parse_time(entry: dict):
    raw = entry.get("StartUTC") or entry.get("time") or ""
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_timezone.utc)


def _read_new_lines(path: str):
    """Returns (complete lines, new offset, inode). Starts over if the file was rotated."""
    stat = os.stat(path)
    cursor, _ = LogCursor.objects.get_or_create(path=path)
    offset = cursor.offset if cursor.inode == stat.st_ino and cursor.offset <= stat.st_size else 0
    with open(path, "rb") as fh:
        fh.seek(offset)
        data = fh.read(MAX_BYTES_PER_RUN)
    end = data.rfind(b"\n") + 1  # never read a half-written line
    return data[:end].decode("utf-8", "replace").splitlines(), offset + end, stat.st_ino


def ingest(path: str | None = None) -> int:
    """Adds the new access-log lines to the stats. Returns how many requests were counted."""
    log_path = path or getattr(settings, "TRAEFIK_ACCESS_LOG", "")
    if not log_path or not os.path.exists(log_path):
        return 0
    lines, new_offset, inode = _read_new_lines(log_path)
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        host, when = (entry.get("RequestHost") or "").lower(), _parse_time(entry)
        if host and when:
            entries.append((host, when, entry))
    envs = dict(Domain.objects.filter(hostname__in={e[0] for e in entries}).values_list("hostname", "environment_id"))

    minutes = defaultdict(lambda: [0, 0, 0])  # (env, minute) -> requests, errors, total_ms
    routes = defaultdict(lambda: [0, 0])  # (env, hour, path) -> requests, total_ms
    per_hour_paths = defaultdict(set)
    counted = 0
    for host, when, entry in entries:
        env_id = envs.get(host)
        if not env_id:
            continue
        ms = int((entry.get("Duration") or 0) / 1_000_000)
        status = int(entry.get("DownstreamStatus") or 0)
        minute, hour = when.replace(second=0, microsecond=0), when.replace(minute=0, second=0, microsecond=0)
        m = minutes[(env_id, minute)]
        m[0] += 1
        m[1] += 1 if status >= 500 else 0
        m[2] += ms
        path = normalise_path(entry.get("RequestPath"))
        seen = per_hour_paths[(env_id, hour)]
        if path not in seen and len(seen) >= MAX_PATHS_PER_ENV_HOUR:
            path = "(other)"
        seen.add(path)
        r = routes[(env_id, hour, path)]
        r[0] += 1
        r[1] += ms
        counted += 1

    for (env_id, minute), (n, errors, total) in minutes.items():
        _, created = RequestStat.objects.get_or_create(environment_id=env_id, minute=minute, defaults={"requests": n, "errors": errors, "total_ms": total})
        if not created:
            RequestStat.objects.filter(environment_id=env_id, minute=minute).update(requests=F("requests") + n, errors=F("errors") + errors, total_ms=F("total_ms") + total)
    for (env_id, hour, path), (n, total) in routes.items():
        _, created = RouteStat.objects.get_or_create(environment_id=env_id, hour=hour, path=path, defaults={"requests": n, "total_ms": total})
        if not created:
            RouteStat.objects.filter(environment_id=env_id, hour=hour, path=path).update(requests=F("requests") + n, total_ms=F("total_ms") + total)
    LogCursor.objects.filter(path=log_path).update(offset=new_offset, inode=inode)
    return counted


@shared_task
def ingest_access_log() -> int:
    counted = ingest()
    cutoff = timezone.now() - timedelta(days=KEEP_DAYS)
    RequestStat.objects.filter(minute__lt=cutoff).delete()
    RouteStat.objects.filter(hour__lt=cutoff).delete()
    return counted


def traffic_now(env, minutes: int = 5) -> dict:
    """Requests per minute, average response time and 5xx rate over the last few minutes."""
    since = timezone.now() - timedelta(minutes=minutes)
    rows = list(RequestStat.objects.filter(environment=env, minute__gte=since))
    total = sum(r.requests for r in rows)
    if not total:
        return {"rpm": 0.0, "avg_ms": 0.0, "error_rate": 0.0}
    return {
        "rpm": round(total / minutes, 1),
        "avg_ms": round(sum(r.total_ms for r in rows) / total, 1),
        "error_rate": round(sum(r.errors for r in rows) / total * 100, 2),
    }


def request_history(env, hours: int) -> dict:
    """minute -> requests, for the Monitor chart."""
    since = timezone.now() - timedelta(hours=hours)
    return {r.minute: r.requests for r in RequestStat.objects.filter(environment=env, minute__gte=since)}


def slow_routes(env, hours: int, limit: int = 10, min_requests: int = 3) -> list:
    since = timezone.now() - timedelta(hours=hours)
    agg = defaultdict(lambda: [0, 0])
    for r in RouteStat.objects.filter(environment=env, hour__gte=since.replace(minute=0, second=0, microsecond=0)):
        agg[r.path][0] += r.requests
        agg[r.path][1] += r.total_ms
    rows = [(p, t / n, n) for p, (n, t) in agg.items() if n >= min_requests]
    return sorted(rows, key=lambda x: x[1], reverse=True)[:limit]

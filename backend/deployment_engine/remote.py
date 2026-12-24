"""
The web process has no access to Docker, on purpose: whoever controls Docker
controls the whole server, so only the Celery worker gets the socket. The views
still need short engine calls (logs, metrics, stop, start, delete), so in the
web process get_engine() returns a WorkerEngine: it hands each call to the
worker and waits a moment for the answer.

Set ENGINE_VIA_WORKER=True for the web process only (docker-compose.prod.yml
does). These calls use their own `ops` queue, so a long build in the main queue
never makes a logs page wait.

Long work (deploy, dump, restore) does not belong here: see environments/long_ops.py.
"""

import dataclasses
import sys
from datetime import datetime

from celery import shared_task
from decouple import config

WAIT_SECONDS = 45
QUEUE = "ops"


def use_worker() -> bool:
    if "celery" in (sys.argv[0] if sys.argv else ""):
        return False
    return config("ENGINE_VIA_WORKER", default=False, cast=bool)


def _types():
    from deployment_engine.adapter import EnvironmentMetrics, EnvironmentStatus, LogLine

    return {c.__name__: c for c in (EnvironmentMetrics, EnvironmentStatus, LogLine)}


def pack(value):
    if dataclasses.is_dataclass(value):
        return {"__type__": type(value).__name__, **{f.name: pack(getattr(value, f.name)) for f in dataclasses.fields(value)}}
    if isinstance(value, datetime):
        return {"__type__": "datetime", "iso": value.isoformat()}
    return value


def unpack(value):
    if isinstance(value, list):
        return [unpack(v) for v in value]
    if isinstance(value, dict) and "__type__" in value:
        if value["__type__"] == "datetime":
            return datetime.fromisoformat(value["iso"])
        fields = {k: unpack(v) for k, v in value.items() if k != "__type__"}
        return _types()[value["__type__"]](**fields)
    return value


# What the web process may ask for. Everything else must run in a worker task of its own.
SHORT_CALLS = {"stop", "resume", "inspect", "delete", "net_bytes", "get_metrics", "stream_logs", "guard_mail"}  # restart and route changes go through long_ops


@shared_task(name="deployment_engine.engine_call")
def engine_call(method: str, environment_id: str, args: list):
    from deployment_engine.adapter import get_engine
    from environments.models import Environment

    if method not in SHORT_CALLS:
        return {"error": f"{method} is not allowed."}
    environment = Environment.objects.select_related("project", "server").get(pk=environment_id)
    try:
        result = getattr(get_engine(), method)(environment, *[unpack(a) for a in args])
        if method == "stream_logs":
            result = [pack(line) for line in result]
        return {"result": pack(result)}
    except Exception as exc:  # noqa: BLE001  (sent back and raised in the web process)
        return {"error": str(exc)[:2000] or type(exc).__name__}


class WorkerEngine:
    """Looks like DockerEngine to the views."""

    records_history = True

    def __getattr__(self, name):
        if name in SHORT_CALLS:
            return lambda environment, *args, **kw: self._call(name, environment, *args, *kw.values())
        # These only read or write the platform's own database, so they need no Docker and run right here.
        if name in ("get_metrics_history", "get_slow_routes", "set_secrets", "set_maintenance_mode"):
            from deployment_engine.docker_engine import DockerEngine

            return getattr(DockerEngine(), name)
        raise AttributeError(f"{name} is long work or needs Docker: run it in a worker task (environments/long_ops.py).")

    def _call(self, method, environment, *args):
        from celery.exceptions import TimeoutError as CeleryTimeout

        job = engine_call.apply_async(args=[method, str(environment.pk), [pack(a) for a in args]], queue=QUEUE, expires=WAIT_SECONDS + 15)
        try:
            answer = job.get(timeout=WAIT_SECONDS)
        except CeleryTimeout as exc:
            raise RuntimeError("The hosting worker did not answer in time. Try again in a moment.") from exc
        except Exception as exc:  # noqa: BLE001  (views expect RuntimeError, whatever went wrong on the way)
            raise RuntimeError(f"The hosting worker could not do this: {type(exc).__name__}.") from exc
        finally:
            job.forget()
        if "error" in answer:
            raise RuntimeError(answer["error"])
        if method == "delete":
            environment.refresh_from_db(fields=["db_ref", "db_url"])
        return unpack(answer["result"])

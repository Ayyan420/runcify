"""Wake a sleeping environment when someone visits its address.

With WAKE_ON_VISIT=True the proxy sends every host it has no running site for to this app (a
low-priority catch-all route, see docs/dev/24-wake-on-visit.md). If the host belongs to a sleeping
environment we start it and show a page that reloads itself until the site answers.
"""

import logging

from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.http.request import validate_host

log = logging.getLogger(__name__)
LOCK_SECONDS = 120

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="3"><title>Waking up</title>
<style>body{{font:16px system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;background:#0f172a;color:#e2e8f0}}
main{{text-align:center;padding:24px}}.d{{width:36px;height:36px;border:4px solid #334155;border-top-color:#38bdf8;border-radius:50%;margin:0 auto 18px;animation:s 1s linear infinite}}
@keyframes s{{to{{transform:rotate(360deg)}}}}p{{color:#94a3b8}}</style></head>
<body><main><div class="d"></div><h1>{title}</h1><p>{text}</p></main></body></html>"""


def _page(title: str, text: str, status: int) -> HttpResponse:
    res = HttpResponse(PAGE.format(title=title, text=text), status=status, content_type="text/html; charset=utf-8")
    res["Retry-After"] = "3"
    res["Cache-Control"] = "no-store"
    return res


def wake(env, actor=None) -> None:
    """Starts a sleeping environment. Shared by the Wake button, the visit trigger and tests."""
    from audit.models import record
    from deployment_engine.adapter import get_engine
    from environments.maintenance import mark_active
    from environments.models import Environment

    get_engine().resume(env)
    Environment.objects.filter(pk=env.pk).update(status="running")
    mark_active(env)
    record("environment.woke", env, actor=actor, reason="visit" if actor is None else "manual")


@shared_task
def wake_environment(environment_id: str) -> None:
    from environments.models import Environment

    env = Environment.objects.filter(pk=environment_id, status="sleeping").select_related("project").first()
    if not env:
        return
    try:
        wake(env)
    except Exception:
        log.exception("wake on visit failed for %s", environment_id)
    finally:
        cache.delete(f"wake:{environment_id}")


class WakeOnVisitMiddleware:
    """First in the stack so it runs before Django checks the Host header."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, "WAKE_ON_VISIT", False):
            return self.get_response(request)
        host = request.META.get("HTTP_HOST", "").split(":")[0].lower()
        if not host or validate_host(host, settings.ALLOWED_HOSTS):  # handles "*" and ".example.com" wildcards
            return self.get_response(request)
        return self._visit(host)

    def _visit(self, host: str) -> HttpResponse:
        from environments.models import Domain
        from environments.views import _subscription_locked

        domain = Domain.objects.filter(hostname=host).select_related("environment__project__subscription").first()
        if not domain:
            return HttpResponse("Not found", status=404, content_type="text/plain")
        env = domain.environment
        if env.status == "sleeping":
            if _subscription_locked(env.project):
                return _page("This site is paused", "Its owner needs to sort out billing before it can start again.", 402)
            if cache.add(f"wake:{env.id}", 1, LOCK_SECONDS):  # one start per visit burst
                wake_environment.delay(str(env.id))
            return _page("Waking this site up", "It was asleep to save resources. It will be ready in a few seconds.", 503)
        if env.status == "running":
            return _page("Almost there", "The site is starting. This page reloads on its own.", 503)
        return _page("This site is not available", "It is not running right now.", 503)

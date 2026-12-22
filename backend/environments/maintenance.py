"""Scheduled upkeep: put idle staging to sleep, and free disk on servers."""

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from audit.models import record
from branding.models import PlatformConfig
from deployment_engine.adapter import get_engine
from environments.models import Environment
from notifications.utils import notify_project

log = logging.getLogger(__name__)

# Bytes an idle app still moves per check (cron, keep-alives). More than this counts as real use.
ACTIVITY_THRESHOLD_BYTES = 50_000


def mark_active(environment) -> None:
    Environment.objects.filter(pk=environment.pk).update(last_active_at=timezone.now())


@shared_task
def sleep_idle_environments() -> int:
    """
    Stops staging/development environments that have had no traffic for
    PlatformConfig.staging_sleep_hours. Production is never put to sleep.
    Data is kept; Wake (or a deploy) starts the environment again.
    """
    platform = PlatformConfig.objects.first()
    platform_hours = getattr(platform, "staging_sleep_hours", 24)
    engine = get_engine()
    if not hasattr(engine, "net_bytes"):
        return 0
    slept = 0
    now = timezone.now()
    for env in Environment.objects.filter(kind__in=["staging", "development"], status="running").select_related("project__subscription__plan"):
        plan = getattr(getattr(env.project, "subscription", None), "plan", None)
        hours = platform_hours if plan is None or plan.staging_sleep_hours is None else plan.staging_sleep_hours  # a plan can override the platform value
        if not hours or env.keep_awake:
            continue
        try:
            total = engine.net_bytes(env)
        except Exception:
            log.exception("net_bytes failed for %s", env.id)
            continue
        if total is None:
            continue
        busy = total < env.last_net_bytes or total - env.last_net_bytes > ACTIVITY_THRESHOLD_BYTES  # a restart resets the counter
        if busy or env.last_active_at is None:
            Environment.objects.filter(pk=env.pk).update(last_net_bytes=total, last_active_at=now)
            continue
        Environment.objects.filter(pk=env.pk).update(last_net_bytes=total)
        if now - env.last_active_at < timedelta(hours=hours):
            continue
        try:
            engine.stop(env)
        except Exception:
            log.exception("could not put %s to sleep", env.id)
            continue
        Environment.objects.filter(pk=env.pk).update(status="sleeping")
        record("environment.slept", env, reason="idle", idle_hours=hours)
        notify_project(env.project, "environment_sleeping", f"{env.get_kind_display()} ({env.branch}) is asleep",
                       f"No traffic for {hours} hours, so it was stopped to save resources. Open it and press Wake, or deploy, to start it again.", severity="info")
        slept += 1
    return slept


@shared_task
def cleanup_servers() -> int:
    """Prunes dangling images and old build cache on every active server (Docker engine only)."""
    from infrastructure.models import Server

    engine = get_engine()
    if not hasattr(engine, "cleanup"):
        return 0
    done = 0
    for server in Server.objects.filter(status="active"):
        try:
            log.info("cleanup %s: %s", server.name, engine.cleanup(server))
            done += 1
        except Exception:
            log.exception("cleanup failed on %s", server.name)
    return done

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


def _far_over_storage(engine, env, plan) -> bool:
    """A staging that writes without end would fill the disk everybody shares. At twice its plan's storage it is stopped; its data is kept."""
    limit = getattr(plan, "storage_gb", 0) or 0
    if not limit:
        return False
    try:
        used = engine.get_metrics(env).disk_used_gb
    except Exception:  # noqa: BLE001
        return False
    if used <= limit * 2:
        return False
    try:
        engine.stop(env)
    except Exception:  # noqa: BLE001
        log.exception("could not stop %s, which uses %.1f GB", env.id, used)
        return False
    Environment.objects.filter(pk=env.pk).update(status="sleeping")
    record("environment.slept", env, reason="storage", used_gb=round(used, 1), limit_gb=limit)
    notify_project(env.project, "storage_quota_warning", f"{env.get_kind_display()} ({env.branch}) was stopped: it uses {used:.1f} GB",
                   f"Your plan includes {limit} GB. Nothing was deleted. Wake it, remove what it wrote, or refresh it from production.", severity="critical")
    return True


@shared_task
def guard_mail() -> int:
    """Puts the rules that stop stagings from sending mail back on every server. A reboot or a firewall restart drops them."""
    engine = get_engine()
    if not hasattr(engine, "guard_mail"):
        return 0
    done, seen = 0, set()
    for env in Environment.objects.exclude(kind="production").exclude(status__in=["deleting", "stopped"]).select_related("server", "project"):
        if env.server_id not in seen:
            seen.add(env.server_id)
            done += bool(engine.guard_mail(env))
    return done


@shared_task
def guard_neighbours() -> int:
    """Keeps apps of different customers apart also after a reboot or a crash: a container that starts by itself has lost its rule."""
    engine = get_engine()
    if not hasattr(engine, "guard_neighbours"):
        return 0
    return sum(bool(engine.guard_neighbours(env)) for env in Environment.objects.filter(status="running").select_related("server", "project"))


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
        if _far_over_storage(engine, env, plan):
            slept += 1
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

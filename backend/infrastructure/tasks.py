"""
Hourly capacity sweep (registered in runcify/celery.py's beat_schedule).
Two independent things, both driven by PlatformConfig.min_free_disk_percent:

1. A shared server whose free disk has dropped to (or below) that
   reserved percentage gets the operator emailed once (not every hour it
   stays low -- see Server.last_capacity_alert_at), plus it shows up on
   the real-time Ops Panel dashboard (core/dashboard.py, not part of this
   task -- that reads the same numbers live on every page load).
2. A project whose own real disk usage has gotten within that same
   percentage of its own plan.storage_gb + extra_storage_gb quota gets
   its owner a real dashboard notification -- distinct from #1, since a
   customer can act on "you're near your own quota" but not on "the
   shared server you happen to be on is tight," which only the operator
   can fix.

Neither of these caps what a container can actually write to disk --
that still needs real filesystem-level enforcement (see docs/dev/10-
operations-runbook.md); this is the honest, buildable-today half: warn
before someone hits the wall, and stop selling/placing more than a
server actually has room for (deployment_engine/placement.py,
billing/views.py).
"""

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from branding.alerts import alert_operator
from infrastructure.models import Server, min_free_disk_percent
from notifications.utils import notify_project


def _server_capacity_check(reserve_percent: int) -> None:
    for server in Server.objects.filter(is_dedicated=False, status="active"):
        threshold_gb = server.total_disk_gb * reserve_percent / 100
        free_gb = server.free_disk_gb()
        is_low = free_gb <= threshold_gb

        if is_low and not server.last_capacity_alert_at:
            free_pct = round(max(free_gb, 0) / server.total_disk_gb * 100, 1) if server.total_disk_gb else 0
            alert_operator(
                f"Server '{server.name}' is low on disk ({free_pct}% free)",
                (
                    f"'{server.name}' has {free_gb:.1f}GB free out of {server.total_disk_gb}GB total "
                    f"({free_pct}% free), at or below the configured {reserve_percent}% reserve. "
                    "New projects, staging/dev environments, storage add-ons, and plan upgrades that "
                    "would need more disk on this server are now being blocked until capacity is added."
                ),
            )
            server.last_capacity_alert_at = timezone.now()
            server.save(update_fields=["last_capacity_alert_at"])
        elif not is_low and server.last_capacity_alert_at:
            # Back above the reserve -- clear the marker so a later dip alerts again.
            server.last_capacity_alert_at = None
            server.save(update_fields=["last_capacity_alert_at"])


def _project_quota_check(reserve_percent: int) -> None:
    from deployment_engine.adapter import get_engine
    from environments.models import Environment

    recent_warning_cutoff = timezone.now() - timedelta(hours=24)

    productions = Environment.objects.filter(kind="production").exclude(status__in=["stopped", "deleting"]).select_related(
        "project__subscription__plan"
    )
    for env in productions:
        subscription = getattr(env.project, "subscription", None)
        plan = getattr(subscription, "plan", None)
        if not plan:
            continue
        quota_gb = plan.storage_gb + getattr(subscription, "extra_storage_gb", 0)
        if quota_gb <= 0:
            continue

        try:
            used_gb = get_engine().get_metrics(env).disk_used_gb
        except (NotImplementedError, RuntimeError):
            continue  # metrics unavailable this hour -- try again next run, don't guess

        if used_gb < quota_gb * (1 - reserve_percent / 100):
            continue

        already_warned = env.project.notifications.filter(
            kind="storage_quota_warning", created_at__gte=recent_warning_cutoff
        ).exists()
        if already_warned:
            continue

        notify_project(
            env.project,
            kind="storage_quota_warning",
            title="Storage nearing your plan's limit",
            message=(
                f"This project is using {used_gb:.1f}GB of its {quota_gb}GB storage quota. "
                "Add extra storage or upgrade your plan to avoid running out."
            ),
            severity="warning",
        )


@shared_task
def check_storage_capacity() -> None:
    reserve_percent = min_free_disk_percent()
    if reserve_percent <= 0:
        return
    _server_capacity_check(reserve_percent)
    _project_quota_check(reserve_percent)

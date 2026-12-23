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


@shared_task
def provision_server(request_id: str) -> None:
    """Fulfils a ServerProvisionRequest (see infrastructure/cloud.py)."""
    from infrastructure import cloud
    from infrastructure.models import ServerProvisionRequest

    req = ServerProvisionRequest.objects.select_related("account").get(pk=request_id)
    if req.status != "queued":
        return
    try:
        cloud.provision(req)
    except Exception:
        pass  # the reason is already stored on the request, and cleanup done


@shared_task
def take_server_snapshot(snapshot_id: str) -> None:
    """Starts one whole-server snapshot (see infrastructure/cloud.py)."""
    from infrastructure import cloud
    from infrastructure.models import ServerSnapshot

    snap = ServerSnapshot.objects.select_related("server").get(pk=snapshot_id)
    if snap.status != "queued":
        return
    try:
        cloud.take_snapshot(snap)
    except Exception as exc:  # noqa: BLE001
        snap.status, snap.detail = "failed", str(exc)[:490]
        snap.save(update_fields=["status", "detail"])


@shared_task
def refresh_snapshots() -> None:
    """Every 15 minutes: ask the provider how the snapshots still being made are doing."""
    from infrastructure import cloud
    from infrastructure.models import ServerSnapshot

    for snap in ServerSnapshot.objects.filter(status="creating").select_related("server"):
        try:
            cloud.refresh_snapshot(snap)
        except Exception:  # noqa: BLE001  (try again next time)
            pass


@shared_task
def weekly_server_snapshots() -> int:
    """Sunday night, only when AUTO_SERVER_SNAPSHOTS=True: snapshot every provisioned server and keep the newest AUTO_SNAPSHOT_KEEP."""
    from django.conf import settings

    from infrastructure import cloud
    from infrastructure.models import Server, ServerSnapshot

    if not getattr(settings, "AUTO_SERVER_SNAPSHOTS", False):
        return 0
    keep, made = max(1, int(getattr(settings, "AUTO_SNAPSHOT_KEEP", 3))), 0
    for server in Server.objects.filter(status="active", provision_request__instance_id__gt=""):
        snap = ServerSnapshot.objects.create(server=server, label=f"auto-{server.name}-{timezone.now():%Y%m%d}")
        take_server_snapshot(str(snap.pk))
        made += 1
        old = list(ServerSnapshot.objects.filter(server=server, label__startswith="auto-", status="ready").order_by("-created_at")[keep:])
        for o in old:
            try:
                cloud.delete_snapshot(o)
            except Exception:  # noqa: BLE001
                pass
    return made


@shared_task
def after_power_on(server_id: str) -> None:
    """A minute after a server was switched on: take over a changed address and point DNS at it."""
    from infrastructure import cloud, dns
    from infrastructure.models import Server

    server = Server.objects.get(pk=server_id)
    if cloud.refresh_address(server):
        for environment in server.environments.exclude(status="deleting"):
            dns.sync_environment(environment)  # never raises

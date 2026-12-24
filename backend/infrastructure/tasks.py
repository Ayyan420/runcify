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

    # Taken in one step: a message that is delivered twice must not buy two machines.
    if not ServerProvisionRequest.objects.filter(pk=request_id, status="queued").update(status="creating", updated_at=timezone.now()):
        return
    req = ServerProvisionRequest.objects.select_related("account", "project").get(pk=request_id)
    try:
        cloud.provision(req)
    except Exception as exc:  # noqa: BLE001
        if req.status != "failed":  # stopped before a machine existed; otherwise the reason is stored already and the machine cleaned up
            req.set_status("failed", str(exc)[:900])
    if req.project_id:
        from infrastructure import dedicated

        dedicated.server_ready(req) if req.status == "ready" else dedicated.server_failed(req)


@shared_task
def install_server_proxy(server_id: str) -> None:
    from audit.models import record
    from infrastructure import cloud

    server = Server.objects.get(pk=server_id)
    try:
        cloud.install_proxy(server.hostname_or_ip, server.ssh_key_path, server.ssh_user, server.ssh_port)
        result = "The web proxy runs."
    except Exception as exc:  # noqa: BLE001
        result = str(exc)[:300]
    record("server.proxy_installed", server, result=result)


@shared_task
def check_dedicated_servers() -> None:
    from infrastructure import dedicated

    dedicated.check()


@shared_task
def release_dedicated_server(project_id: str) -> None:
    from infrastructure import dedicated
    from projects.models import Project

    dedicated.release(Project.objects.get(pk=project_id))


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


LOAD_READINGS = 3  # five minutes apart: a short peak is normal


@shared_task
def check_server_load() -> int:
    """Every five minutes: how busy each server is as a whole. Staff get one e-mail when CPU, memory or disk stays above the limit in Platform configuration."""
    import logging

    from branding.models import PlatformConfig
    from deployment_engine.adapter import get_engine
    from infrastructure.models import ServerSample

    engine = get_engine()
    if not hasattr(engine, "host_load"):
        return 0
    platform = PlatformConfig.objects.first()
    limit, done = (platform.server_alert_percent if platform else 90), 0
    for server in Server.objects.filter(status="active"):
        try:
            load = engine.host_load(server)
        except Exception as exc:  # noqa: BLE001  (one server away must not hide the others)
            logging.getLogger(__name__).warning("load of %s is unknown: %s", server.name, exc)
            continue
        ServerSample.objects.create(server=server, cpu_percent=load["cpu"], ram_percent=load["ram"], disk_percent=load["disk"])
        done += 1
        recent = list(ServerSample.objects.filter(server=server)[:LOAD_READINGS])
        high = [label for field, label in (("cpu_percent", "CPU"), ("ram_percent", "memory"), ("disk_percent", "disk"))
                if limit and len(recent) == LOAD_READINGS and all(getattr(r, field) >= limit for r in recent)]
        if high and not server.last_load_alert_at:
            now = recent[0]
            alert_operator(f"Server '{server.name}' is very busy: {', '.join(high)}",
                           f"For 15 minutes at or above {limit}%. Now: CPU {now.cpu_percent:.0f}%, memory {now.ram_percent:.0f}%, disk {now.disk_percent:.0f}%. "
                           "Move a project to another server, add one, or look for an app that misbehaves (Admin, Infrastructure).")
            Server.objects.filter(pk=server.pk).update(last_load_alert_at=timezone.now())
        elif not high and server.last_load_alert_at:
            Server.objects.filter(pk=server.pk).update(last_load_alert_at=None)
    ServerSample.objects.filter(created_at__lt=timezone.now() - timedelta(days=14)).delete()
    return done


@shared_task
def clean_server(server_id: str) -> str:
    """Staff pressed Clean: remove unused images and old build cache now instead of tonight."""
    from audit.models import record
    from deployment_engine.adapter import get_engine

    server = Server.objects.get(pk=server_id)
    engine = get_engine()
    result = engine.cleanup(server) if hasattr(engine, "cleanup") else "This engine cleans up by itself."
    record("server.cleaned", server, result=str(result)[:300])
    return result


@shared_task
def sync_all_dns() -> int:
    """Staff pressed Sync: compare the DNS record of every running environment with the server it is on."""
    from environments.models import Environment
    from infrastructure import dns

    done = 0
    for env in Environment.objects.exclude(status__in=["deleting", "stopped"]).select_related("server"):
        dns.sync_environment(env)
        done += 1
    return done

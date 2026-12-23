"""
docs/dev/05-deployment-engine-adapter.md deploy sequence, implemented as a
Celery task so a deploy survives the triggering request/browser tab
closing and can be retried. This is the generic path (Node/Django/
FastAPI/Flask/Dockerfile); the Odoo-specific pipeline (backup, maintenance
window, targeted module update, rollback -- docs/dev/06-odoo-pipeline.md)
lives in environments/odoo_tasks.py and is routed to by trigger_deployment()
below based on project.stack.
"""

import time
from datetime import timedelta

from celery import shared_task
from django.db.models import Q
from django.utils import timezone

from audit.models import record
from branding.alerts import alert_operator
from branding.models import PlatformConfig
from deployment_engine.adapter import DeploymentStillBuilding, get_engine
from deployment_engine.locks import EnvironmentLocked, environment_deploy_lock
from environments.backup_storage import BackupStorageError, checksum, get_backup_storage
from environments.models import BackupRecord, Deployment, Environment
from notifications.utils import notify_project

# How many extra wait windows (deployment_engine/coolify_engine.py's
# _wait_for_deployment, ~900s each) a build gets before a still-unresolved
# status is actually treated as failed. A large image pull or cold
# nixpacks/build cache can legitimately outrun one window.
_MAX_DEPLOY_WAIT_EXTENSIONS = 3


def _is_superseded(deployment) -> bool:
    """
    True when a newer Deployment already exists for this same environment
    -- meaning this one, if it hasn't reached engine.deploy() yet, is
    chasing a commit the branch has already moved past. Rapid successive
    pushes each create their own real Deployment + Celery task; without
    this, environment_deploy_lock made them queue strictly behind each
    other (never run concurrently -- correct), but nothing stopped every
    single one from still running its own real, full build in turn, even
    though only the last one's result would ever matter. Checked before
    trying the lock at all, and again immediately after acquiring it, so
    at most one build is ever "wasted" (whichever was already actually
    building when a flurry of pushes arrived) rather than N-1 of them.
    """
    return Deployment.objects.filter(
        environment_id=deployment.environment_id, created_at__gt=deployment.created_at
    ).exclude(id=deployment.id).exists()


def _cancel_superseded(deployment) -> None:
    deployment.status = "cancelled"
    deployment.finished_at = timezone.now()
    deployment.save(update_fields=["status", "finished_at"])
    record("deployment.cancelled", deployment, reason="superseded_by_newer_push")


def mark_failed_if_never_ran(environment) -> None:
    if environment.status == "provisioning" and not environment.deployments.filter(status="succeeded").exists():
        environment.status = "failed"
        environment.save(update_fields=["status"])


def _fail_deployment(deployment, environment, reason, **metadata):
    # docs/dev/05-deployment-engine-adapter.md: a failed deploy must never
    # replace a healthy running environment -- we simply don't touch
    # environment.status here.
    # The first deploy ever is different: nothing healthy exists, so say "failed" instead of leaving it on "provisioning" for good.
    mark_failed_if_never_ran(environment)
    deployment.status = "failed"
    deployment.finished_at = timezone.now()
    if "error" in metadata:
        deployment.log_ref = str(metadata["error"])
        deployment.save(update_fields=["status", "finished_at", "log_ref"])
    else:
        deployment.save(update_fields=["status", "finished_at"])
    record("deployment.failed", deployment, metadata={"reason": reason, **metadata})
    notify_project(
        environment.project, "deployment_failed",
        f"Deployment failed on {environment.kind} ({environment.branch})",
        (metadata.get("error") or metadata.get("detail") or reason)[:2000], severity="critical",
    )


def _finish_deploy(deployment, environment, engine, handle):
    """
    Health check + success, shared by the normal deploy path and by
    resume_deployment_wait's path after a DeploymentStillBuilding resume,
    so a slow build that eventually finishes goes through the exact same
    finish sequence either way.
    """
    deployment.status = "deploying"
    deployment.image_ref = handle.image_ref
    deployment.save(update_fields=["status", "image_ref"])

    # A Coolify deployment reporting "finished" (waited for inside
    # engine.deploy()) means the new container has *started* -- not that
    # its own Docker healthcheck has converged yet
    # (health_check_start_period/interval/retries is a separate, slightly
    # slower clock). A single immediate inspect() here raced that and
    # failed perfectly good deploys outright. Only surfaced by real
    # Django/Odoo deploys that happened to get inspected right in that
    # gap; FakeEngine's status is synchronous and never has this race.
    status = engine.inspect(environment)
    for _ in range(5):
        if status.healthy:
            break
        time.sleep(3)
        status = engine.inspect(environment)
    if not status.healthy:
        return _fail_deployment(deployment, environment, "health_check_failed", detail=status.detail)

    environment.status = "running"
    environment.container_ref = handle.container_ref
    environment.save(update_fields=["status", "container_ref"])

    deployment.status = "succeeded"
    deployment.finished_at = timezone.now()
    deployment.save(update_fields=["status", "finished_at"])
    record("deployment.succeeded", deployment)

    from infrastructure import dns

    dns.sync_environment(environment)  # never raises; points the address at this server when it is not the wildcard's


@shared_task(bind=True, max_retries=0)
def resume_deployment_wait(self, deployment_id, attempt=1):
    """Continues waiting on a build already in progress after a DeploymentStillBuilding -- never re-triggers engine.deploy()."""
    deployment = Deployment.objects.select_related("environment__project").get(id=deployment_id)
    environment = deployment.environment
    engine = get_engine()
    try:
        with environment_deploy_lock(environment.id):
            try:
                handle = engine.wait_for_deploy(environment, deployment.image_ref)
            except DeploymentStillBuilding as exc:
                if attempt >= _MAX_DEPLOY_WAIT_EXTENSIONS:
                    return _fail_deployment(deployment, environment, "build_timed_out", error=str(exc))
                resume_deployment_wait.apply_async(args=[deployment_id, attempt + 1], countdown=30)
                return
            except Exception as exc:
                return _fail_deployment(deployment, environment, "build_failed", error=str(exc))
            _finish_deploy(deployment, environment, engine, handle)
    except EnvironmentLocked:
        resume_deployment_wait.apply_async(args=[deployment_id, attempt], countdown=15)


@shared_task(bind=True, max_retries=0)
def run_deployment(self, deployment_id):
    deployment = Deployment.objects.select_related("environment__project").get(id=deployment_id)
    environment = deployment.environment

    if _is_superseded(deployment):
        return _cancel_superseded(deployment)

    try:
        with environment_deploy_lock(environment.id):
            if _is_superseded(deployment):
                return _cancel_superseded(deployment)

            deployment.status = "building"
            deployment.started_at = timezone.now()
            deployment.save(update_fields=["status", "started_at"])

            engine = get_engine()
            try:
                handle = engine.deploy(environment, deployment.git_commit_sha)
            except DeploymentStillBuilding as exc:
                # Not a failure -- see resume_deployment_wait.
                deployment.status = "deploying"
                deployment.image_ref = exc.resume_token
                deployment.save(update_fields=["status", "image_ref"])
                resume_deployment_wait.apply_async(args=[deployment_id], countdown=30)
                return
            except Exception as exc:
                return _fail_deployment(deployment, environment, "build_failed", error=str(exc))

            _finish_deploy(deployment, environment, engine, handle)

    except EnvironmentLocked:
        # Another deploy is in flight -- re-queue behind it rather than
        # running concurrently. See the deployment lock rule in
        # docs/dev/05-deployment-engine-adapter.md.
        deployment.status = "queued"
        deployment.save(update_fields=["status"])
        run_deployment.apply_async(args=[deployment_id], countdown=15)
    except Exception as exc:
        # Anything unexpected outside the engine.deploy() call itself
        # (e.g. get_engine() failing to import/construct) previously left
        # the deployment stuck at "building" forever with no failure
        # recorded and nothing to look at. Never leave it silently stuck.
        deployment.status = "failed"
        deployment.finished_at = timezone.now()
        deployment.log_ref = str(exc)
        mark_failed_if_never_ran(environment)
        deployment.save(update_fields=["status", "finished_at", "log_ref"])
        record("deployment.failed", deployment, metadata={"error": str(exc)})
        raise


def trigger_deployment(
    environment: Environment,
    commit_sha: str,
    triggered_by: str,
    github_delivery_id: str = "",
    odoo_modules: list[str] | None = None,
    commit_message: str = "",
    commit_author: str = "",
    commit_url: str = "",
):
    """
    Entry point used by both the GitHub webhook handler and the manual
    "redeploy" API endpoint. Idempotent on github_delivery_id per
    docs/dev/05-deployment-engine-adapter.md. Routes to the Odoo-specific
    pipeline (docs/dev/06-odoo-pipeline.md) or the generic one based on
    project.stack -- everything else about triggering is identical.
    """
    if github_delivery_id:
        existing = Deployment.objects.filter(github_delivery_id=github_delivery_id).first()
        if existing:
            return existing

    deployment = Deployment.objects.create(
        environment=environment,
        git_commit_sha=commit_sha,
        triggered_by=triggered_by,
        github_delivery_id=github_delivery_id,
        odoo_modules=odoo_modules or [],
        commit_message=commit_message[:500],
        commit_author=commit_author[:255],
        commit_url=commit_url,
    )
    if environment.project.stack == "odoo":
        from environments.odoo_tasks import run_odoo_deployment

        run_odoo_deployment.delay(str(deployment.id))
    else:
        run_deployment.delay(str(deployment.id))
    return deployment


def _is_new_iso_week(environment) -> bool:
    """
    True when no scheduled backup has been flagged BackupRecord.is_weekly_marker
    for this environment's current ISO calendar week yet -- meaning the
    next scheduled backup taken should become that week's marker. Compares
    ISO (year, week) tuples rather than a date-range query so it's exact
    across week/year boundaries without relying on a DB-specific ISO-week
    lookup.
    """
    last_marker = BackupRecord.objects.filter(environment=environment, kind="scheduled", is_weekly_marker=True).order_by("-created_at").first()
    if not last_marker:
        return True
    return last_marker.created_at.isocalendar()[:2] != timezone.now().isocalendar()[:2]


def _prune_scheduled_backups(environment, plan, storage):
    """
    docs/dev/16-backup-schedules.md's grandfather-father-son rotation.
    Plan.backup_retention_daily/_weekly were admin-editable and shown in
    billing/serializers.py's plan payload, but nothing ever read them to
    actually delete anything -- scheduled backups accumulated in storage
    forever regardless of the configured retention. Only surfaced by
    asking "which backups get kept, and how," not by any existing test
    (none asserted old backups were ever removed).

    Two independent "keep" sets, unioned:
    - backup_retention_daily: the N most recent kind="scheduled" backups,
      full stop.
    - backup_retention_weekly: the M most recent ones flagged
      is_weekly_marker=True (one per ISO week, set at creation time below)
      -- these survive even after they've aged out of the daily window,
      which is the actual point of a weekly tier: a customer who wants
      "yesterday" AND "4 weeks ago" both recoverable, not just the last N
      backups regardless of how far apart they are.

    Manual and pre_migration backups are never pruned here -- a customer
    explicitly requested those, or they're a safety net tied to a specific
    promote/refresh/redeploy operation, not routine rotation.
    """
    keep_ids = set()
    if plan.backup_retention_daily > 0:
        keep_ids.update(
            BackupRecord.objects.filter(environment=environment, kind="scheduled")
            .order_by("-created_at")[: plan.backup_retention_daily]
            .values_list("id", flat=True)
        )
    if plan.backup_retention_weekly > 0:
        keep_ids.update(
            BackupRecord.objects.filter(environment=environment, kind="scheduled", is_weekly_marker=True)
            .order_by("-created_at")[: plan.backup_retention_weekly]
            .values_list("id", flat=True)
        )
    if plan.backup_retention_daily <= 0 and plan.backup_retention_weekly <= 0:
        return

    stale = BackupRecord.objects.filter(environment=environment, kind="scheduled").exclude(id__in=keep_ids)
    for backup in stale:
        try:
            storage.delete(backup.storage_key)
        except Exception as exc:  # noqa: BLE001 -- a storage-delete failure must not block the loop
            record("backup.prune_failed", environment, error=str(exc), backup_id=str(backup.id))
            continue
        backup.delete()
        record("backup.pruned", environment, backup_id=str(backup.id), kind="scheduled")


def prune_backups_by_age():
    """Manual and safety (pre-migration) backups were never removed, so storage grew without end. Remove them once their days (Admin, Platform settings) are up.
    Scheduled backups are not touched here: a plan's own daily and weekly counts decide those. Returns how many were removed."""
    platform = PlatformConfig.objects.first()
    if platform is not None and not platform.delete_expired_backups:
        return 0
    manual_days = platform.manual_backup_retention_days if platform else 30
    safety_days = platform.safety_backup_retention_days if platform else 7
    now = timezone.now()
    try:
        storage = get_backup_storage(platform)
    except BackupStorageError:
        return 0
    removed = 0
    for kind, days in (("manual", manual_days), ("pre_migration", safety_days)):
        if days <= 0:
            continue
        for backup in BackupRecord.objects.filter(kind=kind, created_at__lt=now - timedelta(days=days)).select_related("environment"):
            try:
                storage.delete(backup.storage_key)
            except Exception as exc:  # noqa: BLE001 -- one failed delete must not stop the rest
                record("backup.prune_failed", backup.environment, error=str(exc), backup_id=str(backup.id))
                continue
            record("backup.expired", backup.environment, backup_id=str(backup.id), kind=kind, days=days)
            backup.delete()
            removed += 1
    return removed


@shared_task
def run_scheduled_backups():
    """
    docs/dev/16-backup-schedules.md: runs via celery-beat (hourly). A
    production Environment is due for a scheduled backup when
    (24h / plan.scheduled_backups_per_day) has elapsed since its last
    scheduled backup -- plan.scheduled_backups_per_day=0 means manual-only,
    skipped entirely. Retention (_prune_scheduled_backups) runs every cycle
    regardless of whether a new backup was just taken, so a plan's
    retention count that's lowered still takes effect on existing backups.
    """
    now = timezone.now()
    try:
        prune_backups_by_age()
    except Exception as exc:  # noqa: BLE001 -- pruning must never stop the backups themselves
        import logging

        logging.getLogger(__name__).warning("Backup pruning failed: %s", exc)
    for environment in Environment.objects.filter(kind="production", status="running").select_related(
        "project__subscription__plan"
    ):
        subscription = getattr(environment.project, "subscription", None)
        if not subscription or subscription.status not in ("trialing", "active"):
            continue
        plan = subscription.plan
        per_day = plan.scheduled_backups_per_day

        try:
            platform = PlatformConfig.objects.first()
            storage = get_backup_storage(platform)
        except BackupStorageError as exc:
            record("backup.scheduled_failed", environment, error=str(exc))
            alert_operator(
                f"Scheduled backup failed for {environment.project.name} ({environment.kind})",
                f"Backup storage is unavailable: {exc}",
            )
            notify_project(
                environment.project, "backup_failed",
                f"Scheduled backup failed on {environment.kind}",
                "Backup storage is temporarily unavailable. This has been reported to the operator.",
                severity="critical",
            )
            continue

        if per_day > 0:
            interval = timedelta(hours=24 / per_day)
            last = BackupRecord.objects.filter(environment=environment, kind="scheduled").order_by("-created_at").first()
            if not last or (now - last.created_at) >= interval:
                try:
                    data = get_engine().dump_data(environment)
                    storage_key, size_bytes = storage.save(environment, data)
                except (BackupStorageError, RuntimeError) as exc:
                    record("backup.scheduled_failed", environment, error=str(exc))
                    alert_operator(
                        f"Scheduled backup failed for {environment.project.name} ({environment.kind})",
                        str(exc),
                    )
                    notify_project(
                        environment.project, "backup_failed",
                        f"Scheduled backup failed on {environment.kind}",
                        str(exc)[:2000],
                        severity="critical",
                    )
                else:
                    backup = BackupRecord.objects.create(
                        environment=environment, kind="scheduled", storage_key=storage_key, size_bytes=size_bytes,
                        checksum=checksum(data), is_weekly_marker=_is_new_iso_week(environment),
                    )
                    record("backup.scheduled", backup)

        _prune_scheduled_backups(environment, plan, storage)


@shared_task
def copy_backups_to_second_storage(limit: int = 25) -> int:
    """Copy backups that have no second copy yet to PlatformConfig.backup_copy_target. Failures are noted and retried next run."""
    from branding.models import PlatformConfig
    from environments.backup_storage import BackupStorageError, checksum, get_copy_storage

    platform = PlatformConfig.objects.first()
    if not platform:
        return 0
    try:
        second = get_copy_storage(platform)
    except BackupStorageError:
        return 0
    if second is None:
        return 0
    primary = get_backup_storage(platform)
    done = 0
    todo = BackupRecord.objects.filter(copied_at__isnull=True).exclude(storage_key="").select_related("environment").order_by("created_at")[:limit]
    for b in todo:
        try:
            data = primary.read(b.storage_key)
            if b.checksum and checksum(data) != b.checksum:
                raise BackupStorageError("The main copy does not match its checksum.")
            key, _ = second.save(b.environment, data)
            b.copy_storage_key, b.copy_target, b.copied_at, b.copy_error = key, platform.backup_copy_target, timezone.now(), ""
            done += 1
        except Exception as exc:  # noqa: BLE001 -- one bad backup must not stop the others
            b.copy_error = str(exc)[:300]
        b.save(update_fields=["copy_storage_key", "copy_target", "copied_at", "copy_error"])
    return done


@shared_task
def verify_backup_copies(limit: int = 25) -> int:
    """Weekly: read the second copies back and compare their checksum. A bad copy is cleared so it is copied again."""
    from branding.models import PlatformConfig
    from environments.backup_storage import BackupStorageError, checksum, get_copy_storage

    platform = PlatformConfig.objects.first()
    try:
        second = get_copy_storage(platform) if platform else None
    except BackupStorageError:
        return 0
    if second is None:
        return 0
    cutoff = timezone.now() - timedelta(days=7)
    good = 0
    qs = BackupRecord.objects.filter(copied_at__isnull=False).exclude(checksum="").filter(
        Q(copy_verified_at__isnull=True) | Q(copy_verified_at__lt=cutoff)
    )[:limit]
    for b in qs:
        try:
            ok = checksum(second.read(b.copy_storage_key)) == b.checksum
        except Exception:  # noqa: BLE001
            ok = False
        if ok:
            b.copy_verified_at, b.copy_error = timezone.now(), ""
            good += 1
        else:
            b.copied_at, b.copy_verified_at, b.copy_error = None, None, "The second copy failed its check and will be copied again."
        b.save(update_fields=["copied_at", "copy_verified_at", "copy_error"])
    return good

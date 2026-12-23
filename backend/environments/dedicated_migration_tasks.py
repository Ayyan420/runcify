"""
Real migration of an existing environment from shared hosting onto an
already-registered dedicated Server, triggered by billing/views.py's
SubscriptionChangePlanView the moment a live-billed plan upgrade makes
Plan.requires_dedicated_server newly apply. Before this, swapping to a
dedicated-tier plan changed nothing about where a project's containers
actually ran -- deployment_engine/placement.py only ever consulted
dedicated-server assignment at first deploy, never on a later upgrade.

Does NOT provision a new cloud server (Linode/EC2/etc.) -- that's a
separate, unbuilt gap (docs/dev/13-infrastructure-and-placement.md). This
assumes the operator has already provisioned the real VM and registered
it as a dedicated Server row; this only moves an existing project's
already-running environment onto it.

Mirrors environments/odoo_tasks.py's proven backup -> risky operation ->
health check -> rollback shape, adapted for moving servers instead of
updating code: dump real data, tear down the old container (freeing its
domain claim and the shared server's capacity), redeploy the same
last-known-good commit on the new server, restore the data into it,
health-check, and only then consider the move real. Any failure rolls
back by redeploying the SAME commit on the ORIGINAL server, so a failed
migration never leaves a customer's project down -- it just fails to move,
leaving the pre-migration backup in place for a retry or manual recovery.
"""

import time

from celery import shared_task
from django.utils import timezone

from audit.models import record
from branding.alerts import alert_operator
from branding.models import PlatformConfig
from deployment_engine.adapter import DeploymentStillBuilding, get_engine
from deployment_engine.locks import EnvironmentLocked, environment_deploy_lock
from environments.backup_storage import BackupStorageError, checksum, get_backup_storage, read_backup
from environments.models import BackupRecord, Deployment, Environment
from notifications.utils import notify_project

_MAX_MIGRATION_WAIT_EXTENSIONS = 3


def _rollback_to_original_server(environment, original_server_id, commit_sha, reason):
    """
    A migration that fails after the old container was already torn down
    must not leave the customer's project simply gone -- redeploy the
    same last-known-good commit back on the server it actually ran on
    before this migration attempt started.
    """
    environment.server_id = original_server_id
    environment.status = "provisioning"
    environment.save(update_fields=["server", "status"])
    engine = get_engine()
    try:
        handle = engine.deploy(environment, commit_sha)
    except DeploymentStillBuilding:
        # Best-effort: the rollback deploy itself is slow. Left as
        # "provisioning" -- visibly mid-recovery; a later unrelated
        # redeploy will naturally converge it to "running".
        pass
    except Exception as exc:
        record("environment.migration_rollback_failed", environment, error=str(exc))
        alert_operator(
            f"Dedicated-server migration AND its rollback both failed for {environment.project.name}",
            f"Environment {environment.id} ({environment.kind}) may be down. Manual recovery needed. Rollback error: {exc}",
        )
        return
    else:
        environment.status = "running"
        environment.container_ref = handle.container_ref
        environment.save(update_fields=["status", "container_ref"])

    record("environment.migration_rolled_back", environment, reason=reason)
    alert_operator(
        f"Dedicated-server migration failed for {environment.project.name}",
        f"Environment {environment.id} ({environment.kind}) failed to migrate ({reason}) and was rolled back "
        "to its original server. The pre-migration backup was kept. Retry once the underlying issue is fixed.",
    )


def _fail_migration(environment, deployment, reason, **metadata):
    if deployment:
        deployment.status = "failed"
        deployment.finished_at = timezone.now()
        deployment.save(update_fields=["status", "finished_at"])
    record("environment.migration_failed", environment, reason=reason, **metadata)


@shared_task(bind=True, max_retries=0)
def migrate_environment_to_dedicated_server(self, environment_id, target_server_id):
    environment = Environment.objects.select_related("project", "server").get(id=environment_id)
    engine = get_engine()
    original_server_id = environment.server_id
    if getattr(engine, "keeps_old_copy", None) is True:
        # The built-in Docker engine can keep the old copy until the new one works; what follows is for engines that cannot.
        from environments import long_ops

        try:
            long_ops._perform("move", environment, None, server_id=str(target_server_id))
        except EnvironmentLocked:
            migrate_environment_to_dedicated_server.apply_async(args=[environment_id, target_server_id], countdown=15)
        except Exception as exc:  # noqa: BLE001
            alert_operator(f"Dedicated-server migration failed for {environment.project.name}", f"{environment.kind} ({environment.id}): {exc}")
        else:
            notify_project(environment.project, "environment_migrated", f"{environment.kind.capitalize()} moved to dedicated hosting", "This environment now runs on your dedicated server.", severity="info")
        return

    try:
        with environment_deploy_lock(environment.id):
            latest_successful = (
                Deployment.objects.filter(environment=environment, status="succeeded").order_by("-created_at").first()
            )
            if not latest_successful:
                # Never actually deployed yet -- nothing running, nothing to
                # move. Just repoint so the *next* deploy lands on the
                # dedicated server directly.
                environment.server_id = target_server_id
                environment.save(update_fields=["server"])
                record("environment.migrated_to_dedicated_server", environment, note="no prior deployment to move")
                return

            environment.status = "migrating"
            environment.save(update_fields=["status"])

            try:
                data = engine.dump_data(environment)
                storage = get_backup_storage(PlatformConfig.objects.first())
                storage_key, size_bytes = storage.save(environment, data)
                backup = BackupRecord.objects.create(
                    environment=environment, kind="pre_migration",
                    storage_key=storage_key, size_bytes=size_bytes, checksum=checksum(data),
                )
                record("backup.created", backup, reason="dedicated_server_migration")
            except (BackupStorageError, RuntimeError) as exc:
                environment.status = "running"
                environment.save(update_fields=["status"])
                _fail_migration(environment, None, "backup_failed", error=str(exc))
                alert_operator(
                    f"Dedicated-server migration blocked for {environment.project.name}",
                    f"Could not back up {environment.kind} before migrating: {exc}. Nothing was touched; retry once fixed.",
                )
                return

            try:
                engine.delete(environment)
            except Exception as exc:
                environment.status = "running"
                environment.save(update_fields=["status"])
                _fail_migration(environment, None, "old_container_teardown_failed", error=str(exc))
                alert_operator(
                    f"Dedicated-server migration blocked for {environment.project.name}",
                    f"Could not stop the existing {environment.kind} container before migrating: {exc}. "
                    "Nothing else was touched; retry once fixed.",
                )
                return

            environment.server_id = target_server_id
            environment.save(update_fields=["server"])
            commit_sha = latest_successful.git_commit_sha
            migration_deployment = Deployment.objects.create(
                environment=environment, git_commit_sha=commit_sha, triggered_by="migration",
            )

            try:
                handle = engine.deploy(environment, commit_sha)
            except DeploymentStillBuilding as exc:
                migration_deployment.status = "deploying"
                migration_deployment.image_ref = exc.resume_token
                migration_deployment.save(update_fields=["status", "image_ref"])
                resume_dedicated_migration_deploy_wait.apply_async(
                    args=[environment_id, migration_deployment.id, original_server_id, exc.resume_token], countdown=30,
                )
                return
            except Exception as exc:
                _fail_migration(environment, migration_deployment, "new_server_deploy_failed", error=str(exc))
                _rollback_to_original_server(environment, original_server_id, commit_sha, "new_server_deploy_failed")
                return

            _finish_dedicated_migration(engine, environment, migration_deployment, handle, data, original_server_id, commit_sha)
    except EnvironmentLocked:
        migrate_environment_to_dedicated_server.apply_async(args=[environment_id, target_server_id], countdown=15)


@shared_task(bind=True, max_retries=0)
def resume_dedicated_migration_deploy_wait(self, environment_id, deployment_id, original_server_id, resume_token, attempt=1):
    """Continues waiting on a build already in progress after a DeploymentStillBuilding -- never re-triggers engine.deploy()."""
    environment = Environment.objects.select_related("project", "server").get(id=environment_id)
    migration_deployment = Deployment.objects.get(id=deployment_id)
    engine = get_engine()
    try:
        with environment_deploy_lock(environment.id):
            try:
                handle = engine.wait_for_deploy(environment, resume_token)
            except DeploymentStillBuilding as exc:
                if attempt >= _MAX_MIGRATION_WAIT_EXTENSIONS:
                    _fail_migration(environment, migration_deployment, "build_timed_out")
                    _rollback_to_original_server(environment, original_server_id, migration_deployment.git_commit_sha, "build_timed_out")
                    return
                resume_dedicated_migration_deploy_wait.apply_async(
                    args=[environment_id, deployment_id, original_server_id, exc.resume_token, attempt + 1], countdown=30,
                )
                return
            except Exception as exc:
                _fail_migration(environment, migration_deployment, "new_server_deploy_failed", error=str(exc))
                _rollback_to_original_server(environment, original_server_id, migration_deployment.git_commit_sha, "new_server_deploy_failed")
                return

            # The dumped bytes aren't passed across this task boundary --
            # re-read them from the pre_migration backup this same
            # migration created before tearing down the old container.
            backup = BackupRecord.objects.filter(environment=environment, kind="pre_migration").order_by("-created_at").first()
            platform = PlatformConfig.objects.first()
            data = read_backup(platform, backup, get_backup_storage(platform))
            _finish_dedicated_migration(
                engine, environment, migration_deployment, handle, data, original_server_id, migration_deployment.git_commit_sha
            )
    except EnvironmentLocked:
        resume_dedicated_migration_deploy_wait.apply_async(
            args=[environment_id, deployment_id, original_server_id, resume_token, attempt], countdown=15,
        )


def _finish_dedicated_migration(engine, environment, deployment, handle, data, original_server_id, commit_sha):
    deployment.status = "deploying"
    deployment.image_ref = handle.image_ref
    deployment.save(update_fields=["status", "image_ref"])

    try:
        engine.restore_data(environment, data)
    except Exception as exc:
        _fail_migration(environment, deployment, "restore_failed", error=str(exc))
        _rollback_to_original_server(environment, original_server_id, commit_sha, "restore_failed")
        return

    status = engine.inspect(environment)
    for _ in range(5):
        if status.healthy:
            break
        time.sleep(3)
        status = engine.inspect(environment)

    if not status.healthy:
        _fail_migration(environment, deployment, "health_check_failed", detail=status.detail)
        _rollback_to_original_server(environment, original_server_id, commit_sha, "health_check_failed")
        return

    environment.status = "running"
    environment.container_ref = handle.container_ref
    environment.save(update_fields=["status", "container_ref"])
    deployment.status = "succeeded"
    deployment.finished_at = timezone.now()
    deployment.save(update_fields=["status", "finished_at"])
    record("environment.migrated_to_dedicated_server", environment)
    notify_project(
        environment.project, "environment_migrated",
        f"{environment.kind.capitalize()} moved to dedicated hosting",
        "This environment now runs on your dedicated server.", severity="info",
    )

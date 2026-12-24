"""
docs/dev/06-odoo-pipeline.md's real sequence for the Odoo stack: backup ->
build/deploy -> maintenance window -> targeted module update -> health
check -> success, or an automatic rollback to the last known-good
deployment on failure. environments/tasks.py's run_deployment() stays the
generic (Node/Django/FastAPI/Flask/Dockerfile) path; trigger_deployment()
routes to whichever task matches project.stack.
"""

import time
from pathlib import Path

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from audit.models import record
from branding.models import PlatformConfig
from deployment_engine.adapter import DeploymentStillBuilding, get_engine
from deployment_engine.locks import EnvironmentLocked, environment_deploy_lock
from environments.backup_storage import BackupStorageError, checksum, get_backup_storage
from environments.models import BackupRecord, Deployment
from environments.odoo_config import normalize_odoo_version
from environments.tasks import _cancel_superseded, _is_superseded, start_version, tell_deployed
from github_integration.client import GitHubIntegrationError, ensure_dockerfile

# Self-contained Dockerfile committed straight into the customer's own
# repo (github_integration.client.ensure_dockerfile) -- built directly
# from the real, public, always-available official `odoo:X.0` image, not
# a custom pre-built base image that would need to live in some container
# registry an operator maintains by hand. curl is needed for the
# dashboard's health check (the stock odoo image doesn't ship it);
# python3-yaml is needed by the entrypoint script below to read the
# customer repo's runcify.yaml.
_ODOO_DOCKERFILE_TEMPLATE = """FROM odoo:{version}.0
USER root
RUN apt-get update \\
    && apt-get install -y --no-install-recommends curl python3-yaml \\
    && rm -rf /var/lib/apt/lists/*
COPY runcify-entrypoint.sh /runcify-entrypoint.sh
RUN chmod +x /runcify-entrypoint.sh
USER odoo
ENTRYPOINT ["/runcify-entrypoint.sh"]
COPY . /mnt/extra-addons
"""

_ODOO_ENTRYPOINT_PATH = Path(__file__).resolve().parent / "odoo_entrypoint.sh"

# How many extra 900s-ish wait windows (deployment_engine/coolify_engine.py's
# _wait_for_deployment) a build gets before a still-unresolved status is
# actually treated as failed. A large image pull or cold nixpacks cache can
# legitimately outrun one window; it must not be reported (and rolled back)
# as failed just because the *first* window elapsed.
_MAX_DEPLOY_WAIT_EXTENSIONS = 3


def _fail_odoo_deployment(engine, environment, deployment, reason, **metadata):
    from environments.tasks import mark_failed_if_never_ran
    from notifications.utils import notify_project

    why = str(metadata.get("error") or metadata.get("detail") or metadata.get("output") or reason.replace("_", " "))
    deployment.status = "failed"
    deployment.finished_at = timezone.now()
    deployment.log_ref = why
    deployment.save(update_fields=["status", "finished_at", "log_ref"])
    mark_failed_if_never_ran(environment)
    record("deployment.failed", deployment, reason=reason, **metadata)
    notify_project(environment.project, "deployment_failed", f"Deployment failed on {environment.kind} ({environment.branch})", why[:2000], severity="critical")
    try:
        engine.set_maintenance_mode(environment, False)
    except Exception:
        pass
    environment.maintenance_mode = False
    environment.save(update_fields=["maintenance_mode"])
    _attempt_rollback(engine, environment, deployment)


def _finish_odoo_deploy(engine, environment, deployment, handle):
    """
    Steps 3-4 of docs/dev/06-odoo-pipeline.md (maintenance window, targeted
    module update, health check, success) -- shared by the normal deploy
    path and by resume_odoo_deployment_wait's path after a
    DeploymentStillBuilding resume, so a slow build that eventually
    finishes goes through the exact same finish sequence either way.
    """
    deployment.status = "deploying"
    deployment.image_ref = handle.image_ref
    deployment.save(update_fields=["status", "image_ref"])

    engine.set_maintenance_mode(environment, True)
    environment.maintenance_mode = True
    environment.save(update_fields=["maintenance_mode"])
    try:
        if deployment.odoo_modules:
            deployment.status = "testing"
            deployment.save(update_fields=["status"])
            result = engine.update_modules(environment, deployment.odoo_modules)
            if result.exit_code != 0:
                return _fail_odoo_deployment(engine, environment, deployment, "module_update_failed", output=result.output)

        engine_status = engine.inspect(environment)
        for _ in range(5):
            if engine_status.healthy:
                break
            time.sleep(3)
            engine_status = engine.inspect(environment)
    finally:
        engine.set_maintenance_mode(environment, False)
        environment.maintenance_mode = False
        environment.save(update_fields=["maintenance_mode"])

    if not engine_status.healthy:
        return _fail_odoo_deployment(engine, environment, deployment, "health_check_failed", detail=engine_status.detail)

    environment.status = "running"
    environment.container_ref = handle.container_ref
    environment.save(update_fields=["status", "container_ref"])
    deployment.status = "succeeded"
    deployment.finished_at = timezone.now()
    deployment.save(update_fields=["status", "finished_at"])
    record("deployment.succeeded", deployment, odoo_modules=deployment.odoo_modules)
    tell_deployed(deployment, environment)

    from infrastructure import dns

    dns.sync_environment(environment)  # never raises


@shared_task(bind=True, max_retries=0)
def resume_odoo_deployment_wait(self, deployment_id, attempt=1):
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
                    return _fail_odoo_deployment(engine, environment, deployment, "build_timed_out", error=str(exc))
                resume_odoo_deployment_wait.apply_async(args=[deployment_id, attempt + 1], countdown=30)
                return
            except Exception as exc:
                return _fail_odoo_deployment(engine, environment, deployment, "build_failed", error=str(exc))
            _finish_odoo_deploy(engine, environment, deployment, handle)
    except EnvironmentLocked:
        resume_odoo_deployment_wait.apply_async(args=[deployment_id, attempt], countdown=15)


@shared_task(bind=True, max_retries=0)
def run_odoo_deployment(self, deployment_id):
    deployment = Deployment.objects.select_related("environment__project").get(id=deployment_id)
    environment = deployment.environment
    engine = get_engine()

    def _fail(reason, **metadata):
        _fail_odoo_deployment(engine, environment, deployment, reason, **metadata)

    if _is_superseded(deployment):
        return _cancel_superseded(deployment)

    try:
        with environment_deploy_lock(environment.id):
            if _is_superseded(deployment):
                return _cancel_superseded(deployment)

            deployment.status = "building"
            deployment.started_at = timezone.now()
            deployment.save(update_fields=["status", "started_at"])

            # 1. Never update Odoo modules without a fresh restore point --
            # except before this environment's first-ever successful
            # deploy, when there is no real Odoo data yet worth protecting.
            # Checking db_ref instead of this would be wrong: a *retry* of
            # a still-never-succeeded first deploy already has a db_ref
            # (engine.deploy()'s _ensure_database() provisioned it, then
            # provisioning is idempotent on retry), but the database is
            # still empty and brand new -- backing it up is pointless and,
            # on a fresh Coolify-managed database, was actually failing
            # deploys outright. Only surfaced by a real first deploy with a
            # real Coolify database; every previous test redeployed an
            # environment that already had a successful prior deploy.
            has_succeeded_before = Deployment.objects.filter(environment=environment, status="succeeded").exists()
            if has_succeeded_before:
                try:
                    platform = PlatformConfig.objects.first()
                    storage = get_backup_storage(platform)
                    data = engine.dump_data(environment)
                    storage_key, size_bytes = storage.save(environment, data)
                    backup = BackupRecord.objects.create(
                        environment=environment,
                        kind="pre_migration",
                        storage_key=storage_key,
                        size_bytes=size_bytes,
                        checksum=checksum(data),
                    )
                    record("backup.created", backup, reason="pre_deploy", deployment_id=str(deployment.id))
                except (BackupStorageError, RuntimeError) as exc:
                    return _fail("pre_deploy_backup_failed", error=str(exc))

            # 2. Build/validate the image. The customer's repo holds only
            # addons (docs/dev/06-odoo-pipeline.md) -- ensure_dockerfile()
            # fills in a real, self-contained Dockerfile the very first
            # time (built straight from the official public odoo:X.0
            # image, no custom pre-built base image or container registry
            # involved) so they never have to write or even know about
            # one; a no-op on every later deploy.
            gh = getattr(environment.project, "github_installation", None)
            commit_sha = deployment.git_commit_sha
            if gh and not gh.installation_id.startswith("manual-") and deployment.triggered_by not in ("commit", "version"):  # a chosen commit is built exactly as it is
                runtime = getattr(environment.project, "runtime_config", None)
                # root_directory, not build_context -- the subfolder this
                # app actually lives in within the repo (e.g. a monorepo's
                # "addons/"), matching deployment_engine/coolify_engine.py's
                # own base_directory (fixed to the same field earlier this
                # session). build_context is a different, Docker-specific
                # concept (the build context *relative to* base_directory,
                # almost always ".") that has nothing to do with where this
                # Dockerfile needs to be committed -- using it here silently
                # wrote the Dockerfile to the repo root while Coolify looked
                # for it inside root_directory, for any Odoo project that
                # actually used a subdirectory. Only surfaced by a real
                # deploy into a real subdirectory; every prior Odoo test
                # used the default (empty) root_directory, where both
                # fields happened to agree.
                build_context = getattr(runtime, "root_directory", "") or "."
                try:
                    version = normalize_odoo_version(
                        environment.project.stack_version or settings.ODOO_DEFAULT_VERSION
                    )
                    new_sha = ensure_dockerfile(
                        installation_id=gh.installation_id,
                        repo_full_name=gh.repo_full_name,
                        branch=environment.branch,
                        path=build_context,
                        dockerfile_content=_ODOO_DOCKERFILE_TEMPLATE.format(version=version),
                        extra_files={"runcify-entrypoint.sh": _ODOO_ENTRYPOINT_PATH.read_text()},
                    )
                except GitHubIntegrationError as exc:
                    return _fail("dockerfile_setup_failed", error=str(exc))
                if new_sha:
                    # The sha this deployment was triggered with is now one
                    # commit behind and lacks the Dockerfile just added --
                    # build the new commit instead, and keep the
                    # Deployment record honest about what was actually built.
                    commit_sha = new_sha
                    deployment.git_commit_sha = new_sha
                    deployment.save(update_fields=["git_commit_sha"])

            try:
                handle = start_version(engine, environment, deployment, commit_sha)
            except DeploymentStillBuilding as exc:
                # Not a failure -- see resume_odoo_deployment_wait. Nothing
                # else in the pipeline (maintenance mode, module update) has
                # started yet, so there's no state to unwind here.
                deployment.status = "deploying"
                deployment.image_ref = exc.resume_token
                deployment.save(update_fields=["status", "image_ref"])
                resume_odoo_deployment_wait.apply_async(args=[deployment_id], countdown=30)
                return
            except Exception as exc:
                return _fail("build_failed", error=str(exc))

            # 3-4. Maintenance window, targeted module update, health check,
            # success -- shared with resume_odoo_deployment_wait.
            _finish_odoo_deploy(engine, environment, deployment, handle)

    except EnvironmentLocked:
        deployment.status = "queued"
        deployment.save(update_fields=["status"])
        run_odoo_deployment.apply_async(args=[deployment_id], countdown=15)


def _attempt_rollback(engine, environment, failed_deployment):
    """
    docs/dev/06-odoo-pipeline.md: "Code rollback and database rollback are
    different operations." This only rolls back the *code* (redeploys the
    last successful image) -- restoring the pre_migration DB backup created
    above is a separate, deliberate action an operator/customer takes via
    the Backups tab, never automatic, since a newer DB with an older image
    can itself be a valid recovery state.
    """
    previous = (
        Deployment.objects.filter(environment=environment, status="succeeded")
        .exclude(id=failed_deployment.id)
        .order_by("-created_at")
        .first()
    )
    if not previous:
        record("deployment.rollback_skipped", failed_deployment, reason="no_previous_successful_deployment")
        return

    rollback = Deployment.objects.create(
        environment=environment,
        git_commit_sha=previous.git_commit_sha,
        triggered_by="rollback",
        started_at=timezone.now(),
    )
    try:
        handle = engine.deploy(environment, previous.git_commit_sha)
        engine_status = engine.inspect(environment)
        for _ in range(5):
            if engine_status.healthy:
                break
            time.sleep(3)
            engine_status = engine.inspect(environment)
        if not engine_status.healthy:
            raise RuntimeError(f"rollback health check failed: {engine_status.detail}")
        environment.status = "running"
        environment.container_ref = handle.container_ref
        environment.save(update_fields=["status", "container_ref"])
        rollback.status = "rolled_back"
        rollback.finished_at = timezone.now()
        rollback.save(update_fields=["status", "finished_at"])
        record("deployment.rolled_back", rollback, restored_commit=previous.git_commit_sha, from_deployment_id=str(failed_deployment.id))
    except Exception as exc:
        rollback.status = "failed"
        rollback.finished_at = timezone.now()
        rollback.save(update_fields=["status", "finished_at"])
        record("deployment.rollback_failed", rollback, error=str(exc))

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
from deployment_engine.adapter import get_engine
from deployment_engine.locks import EnvironmentLocked, environment_deploy_lock
from environments.backup_storage import BackupStorageError, checksum, get_backup_storage
from environments.models import BackupRecord, Deployment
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


@shared_task(bind=True, max_retries=0)
def run_odoo_deployment(self, deployment_id):
    deployment = Deployment.objects.select_related("environment__project").get(id=deployment_id)
    environment = deployment.environment
    engine = get_engine()

    def _fail(reason, **metadata):
        deployment.status = "failed"
        deployment.finished_at = timezone.now()
        deployment.save(update_fields=["status", "finished_at"])
        record("deployment.failed", deployment, reason=reason, **metadata)
        try:
            engine.set_maintenance_mode(environment, False)
        except Exception:
            pass
        environment.maintenance_mode = False
        environment.save(update_fields=["maintenance_mode"])
        _attempt_rollback(engine, environment, deployment)

    try:
        with environment_deploy_lock(environment.id):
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
            if gh and not gh.installation_id.startswith("manual-"):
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
                    version = environment.project.stack_version or settings.ODOO_DEFAULT_VERSION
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
                handle = engine.deploy(environment, commit_sha)
            except Exception as exc:
                return _fail("build_failed", error=str(exc))
            deployment.status = "deploying"
            deployment.image_ref = handle.image_ref
            deployment.save(update_fields=["status", "image_ref"])

            # 3. Maintenance window + targeted module update. Empty
            #    odoo_modules means "no addon changes to apply" -- the
            #    deploy still happens (new image, restart), it just skips
            #    `-u`, which is the whole point of not defaulting to `-u all`.
            engine.set_maintenance_mode(environment, True)
            environment.maintenance_mode = True
            environment.save(update_fields=["maintenance_mode"])
            try:
                if deployment.odoo_modules:
                    deployment.status = "testing"
                    deployment.save(update_fields=["status"])
                    result = engine.update_modules(environment, deployment.odoo_modules)
                    if result.exit_code != 0:
                        return _fail("module_update_failed", output=result.output)

                # 4. Health check, then leave maintenance mode either way.
                # Same race as environments/tasks.py's run_deployment: a
                # container that just started hasn't necessarily converged
                # on its own Docker healthcheck yet.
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
                return _fail("health_check_failed", detail=engine_status.detail)

            environment.status = "running"
            environment.container_ref = handle.container_ref
            environment.save(update_fields=["status", "container_ref"])
            deployment.status = "succeeded"
            deployment.finished_at = timezone.now()
            deployment.save(update_fields=["status", "finished_at"])
            record("deployment.succeeded", deployment, odoo_modules=deployment.odoo_modules)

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

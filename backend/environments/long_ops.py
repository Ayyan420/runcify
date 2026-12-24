"""
Work that takes as long as a build or a database dump: copying production into
a staging, restoring, importing and taking a backup. It must not run inside a web
request (the web server stops a request after two minutes, which would leave an
environment half restored), so with a real engine it runs in the Celery worker.

A view calls run(...). It waits a short while, so quick work still answers with
its real result; after that it raises StillWorking and the view answers "started".
The environment shows "provisioning" until the worker finishes, and the project
is notified if it fails after the visitor stopped waiting.
"""

import sys
import time

from celery import shared_task
from django.db import transaction
from decouple import config

from audit.models import record
from branding.models import PlatformConfig
from deployment_engine.adapter import get_engine
from deployment_engine.locks import EnvironmentLocked, environment_deploy_lock
from environments.backup_storage import BackupStorageError, checksum, get_backup_storage, read_backup
from environments.models import BackupRecord, Environment

WAIT_SECONDS = 20
NO_COMMIT = "0" * 40  # an engine reads this as "the newest commit of the branch"


class StillWorking(Exception):
    """The worker has the job and goes on; the visitor does not have to wait for it."""

    message = "This has started and goes on in the background. It can take a few minutes; the environment shows its state, and you are told if it fails."


# -- the work itself (always returns something JSON can carry) ---------------


def _neutralize_or_stop(engine, target) -> None:
    """A copy of production data must never go on running with production's e-mail and payment settings still active."""
    try:
        result = engine.neutralize(target)
        problem = result.output[-400:] if result is not None and result.exit_code != 0 else ""
    except (NotImplementedError, RuntimeError) as exc:
        problem = str(exc) or type(exc).__name__
    if problem:
        engine.stop(target)
        raise RuntimeError(f"The data was copied but could not be made safe for a test environment, so it was stopped: {problem}")


def _head_commit(target) -> str:
    from github_integration.client import GitHubIntegrationError, branch_head

    gh = getattr(target.project, "github_installation", None)
    if gh and not gh.installation_id.startswith("manual-"):
        try:
            return branch_head(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, branch=target.branch)["sha"]
        except GitHubIntegrationError:
            pass
    return NO_COMMIT


def _save_backup(environment, kind: str, data: bytes) -> BackupRecord:
    key, size = get_backup_storage(PlatformConfig.objects.first()).save(environment, data)
    return BackupRecord.objects.create(environment=environment, kind=kind, storage_key=key, size_bytes=size, checksum=checksum(data))


def _begin(target) -> None:
    target.status = "provisioning"
    target.save(update_fields=["status"])


def _running(target, handle=None) -> None:
    target.status = "running"
    if handle:
        target.container_ref = handle.container_ref
    target.save(update_fields=["status", "container_ref"])


def seed_from_production(target, actor):
    """Deploys target at production's version with a fresh copy of production's data. Empty when production was never deployed."""
    production = Environment.objects.filter(project=target.project, kind="production").first()
    latest = production.deployments.filter(status="succeeded").order_by("-created_at").first() if production else None
    engine = get_engine()
    if not latest:
        _begin(target)
        _running(target, engine.deploy(target, NO_COMMIT))
        return None
    get_backup_storage(PlatformConfig.objects.first())  # an unusable storage must stop this before anything is touched
    dump = engine.dump_data(production)
    backup = _save_backup(production, "pre_migration", dump)
    record("backup.created", backup, actor=actor, reason="staging_seed")
    _begin(target)
    handle = engine.deploy(target, latest.git_commit_sha)
    engine.restore_data(target, dump)
    _neutralize_or_stop(engine, target)
    _running(target, handle)
    return str(backup.id)


def restore_backup(target, actor, backup_id):
    """Deploys target at the version the backup's environment runs, then replaces its data with the backup."""
    backup = BackupRecord.objects.select_related("environment").get(pk=backup_id)
    latest = backup.environment.deployments.filter(status="succeeded").order_by("-created_at").first()
    _begin(target)
    engine = get_engine()
    handle = engine.deploy(target, latest.git_commit_sha if latest else _head_commit(target))
    if backup.storage_key:
        platform = PlatformConfig.objects.first()
        engine.restore_data(target, read_backup(platform, backup, get_backup_storage(platform)))
        if target.kind != "production" and backup.environment.kind == "production":
            _neutralize_or_stop(engine, target)
    _running(target, handle)
    return None


def import_backup(target, actor, backup_id):
    """Puts an uploaded database (already saved as a backup record) into target."""
    backup = BackupRecord.objects.get(pk=backup_id)
    platform = PlatformConfig.objects.first()
    payload = read_backup(platform, backup, get_backup_storage(platform))
    _begin(target)
    engine = get_engine()
    handle = None
    if not target.container_ref:
        latest = target.deployments.filter(status="succeeded").order_by("-created_at").first()
        handle = engine.deploy(target, latest.git_commit_sha if latest else NO_COMMIT)
    engine.restore_data(target, payload)
    if target.kind != "production":
        _neutralize_or_stop(engine, target)
    _running(target, handle)
    return None


def fill_clone(target, actor, backup_id):
    """Puts a backup of the original project into its clone. Always made safe: a clone must not start by writing to the original's customers."""
    backup = BackupRecord.objects.select_related("environment").get(pk=backup_id)
    data = read_backup(PlatformConfig.objects.first(), backup)
    _begin(target)
    engine = get_engine()
    engine.restore_data(target, data)
    _neutralize_or_stop(engine, target)
    _running(target)
    record("project.clone_filled", target.project, actor=actor, source_backup_id=str(backup.id))
    return None


def copy_data(target, actor, source_id):
    """Replaces target's data with a copy of another environment's. Both keep their own code. Takes a safety backup of target first."""
    source = Environment.objects.get(pk=source_id, project=target.project)
    engine = get_engine()
    data = engine.dump_data(source)
    safety = _save_backup(target, "pre_migration", engine.dump_data(target))
    record("backup.created", safety, actor=actor, reason="before_data_copy")
    _begin(target)
    engine.restore_data(target, data)
    if target.kind != "production" and source.kind == "production":
        _neutralize_or_stop(engine, target)
    _running(target)
    return str(safety.id)


def move_to_server(target, actor, server_id):
    """Moves target to another server without losing data. The old copy is only stopped, and stays until the new one works; any failure
    starts it again and removes the half-made new one. The app is offline while its data is copied, so nothing written in between is lost."""
    from infrastructure import dns
    from infrastructure.models import Server

    engine, new_server = get_engine(), Server.objects.get(pk=server_id)
    old = Environment.objects.select_related("project", "server").get(pk=target.pk)  # remembers the old place while target changes
    if old.server_id == new_server.pk:
        return None
    latest = target.deployments.filter(status="succeeded").order_by("-created_at").first()
    if not latest or not hasattr(engine, "stop_app"):
        if latest:
            raise RuntimeError("This hosting engine cannot move a running environment.")
        target.server = new_server  # nothing runs yet: the first deploy goes to the new place
        target.save(update_fields=["server"])
        return None
    _begin(target)
    try:
        engine.stop_app(old)
        data = engine.dump_data(old)
        backup = _save_backup(target, "pre_migration", data)
        record("backup.created", backup, actor=actor, reason="move_to_server")
        target.server, target.db_url = new_server, ""
        if target.db_ref != "none":
            target.db_ref = ""
        target.save(update_fields=["server", "db_ref", "db_url"])
        handle = engine.deploy(target, latest.git_commit_sha)
        engine.restore_data(target, data)
    except Exception as exc:
        if target.server_id == new_server.pk:
            try:
                engine.remove(target)
            except Exception:  # noqa: BLE001  (the new server may be the thing that is broken)
                pass
        target.server, target.db_ref, target.db_url, target.container_ref = old.server, old.db_ref, old.db_url, old.container_ref
        target.save(update_fields=["server", "db_ref", "db_url", "container_ref"])
        engine.resume(old)
        _running(target)
        record("environment.move_failed", target, actor=actor, error=str(exc)[:500])
        raise RuntimeError(f"The move did not work, so it runs on its old server again, with all its data. Reason: {exc}") from exc
    _running(target, handle)
    dns.sync_environment(target)
    try:
        engine.remove(old)
    except Exception as exc:  # noqa: BLE001  (the move itself is done)
        from branding.alerts import alert_operator

        alert_operator(f"Old copy of {target.project.name} is still on {old.server.name}", f"{target.kind} moved to {new_server.name}, but its old containers could not be removed: {exc}")
    record("environment.moved_to_server", target, actor=actor, server=new_server.name)
    return str(backup.id)


def release(target, actor):
    """Restart with the current variables and domains. An engine that cannot do that in place stops and starts the app."""
    engine = get_engine()
    if hasattr(engine, "release"):
        handle = engine.release(target)
        if handle.container_ref != target.container_ref:
            target.container_ref = handle.container_ref
            target.save(update_fields=["container_ref"])
        return None
    engine.stop(target)
    try:
        engine.resume(target)
    except Exception as exc:
        target.status = "sleeping"
        target.save(update_fields=["status"])
        raise RuntimeError("It stopped but could not start again. Use Wake, or deploy it again.") from exc
    return None


def routes_changed(environment) -> None:
    """A domain or certificate changed: take it to the proxy without a build. Never raises and never makes the visitor wait."""
    if environment.status == "running" and runs_in_worker():
        transaction.on_commit(lambda: apply_routes.delay(str(environment.pk)))


@shared_task(name="environments.apply_routes")
def apply_routes(environment_id: str) -> None:
    environment = Environment.objects.select_related("project__workspace", "server").filter(pk=environment_id, status="running").first()
    if not environment or not hasattr(get_engine(), "release"):
        return
    try:
        _perform("release", environment, None)
    except EnvironmentLocked:
        pass  # the deploy in progress reads the new domains itself
    except Exception as exc:  # noqa: BLE001
        from notifications.utils import notify_project

        notify_project(environment.project, "deployment_failed", "A domain change is not live yet", f"{environment.branch}: {str(exc)[:500]}")


def take_backup(target, actor):
    backup = _save_backup(target, "manual", get_engine().dump_data(target))
    record("backup.created", backup, actor=actor)
    return str(backup.id)


OPERATIONS = {"seed": seed_from_production, "restore": restore_backup, "import": import_backup, "copy": copy_data, "backup": take_backup, "release": release, "move": move_to_server, "fill_clone": fill_clone}
TITLES = {"seed": "Copying production's data did not finish", "restore": "A restore did not finish", "import": "A database import did not finish",
          "copy": "Copying data did not finish", "backup": "A backup could not be taken", "release": "A restart did not finish", "move": "A move to another server did not work", "fill_clone": "The data was not copied into this clone"}


# -- running it --------------------------------------------------------------


def _perform(op: str, target, actor, **kwargs):
    if op == "backup":  # reads only: no lock, and a failure says nothing about the environment's own state
        return OPERATIONS[op](target, actor, **kwargs)
    with environment_deploy_lock(target.id):
        try:
            return OPERATIONS[op](target, actor, **kwargs)
        except Exception:
            target.refresh_from_db(fields=["status"])
            if target.status == "provisioning":
                target.status = "failed"
                target.save(update_fields=["status"])
            raise


@shared_task(name="environments.long_op")
def long_op(op: str, target_id: str, actor_id: str | None, kwargs: dict, asked_at: float):
    from accounts.models import User
    from notifications.utils import notify_project

    target = Environment.objects.select_related("project__workspace", "server").get(pk=target_id)
    actor = User.objects.filter(pk=actor_id).first() if actor_id else None
    try:
        return {"result": _perform(op, target, actor, **kwargs)}
    except Exception as exc:  # noqa: BLE001
        kind = "locked" if isinstance(exc, EnvironmentLocked) else "storage" if isinstance(exc, BackupStorageError) else "engine"
        message = str(exc) or type(exc).__name__
        record("environment.long_operation_failed", target, actor=actor, operation=op, error=message[:500])
        if time.time() - asked_at > WAIT_SECONDS:  # nobody is waiting for the answer any more
            notify_project(target.project, "backup_failed", TITLES[op], f"{target.kind.capitalize()} ({target.branch}): {message[:800]}", severity="critical")
        return {"error": message, "kind": kind}


def start(op: str, target, actor, **kwargs) -> None:
    """Starts op and does not wait for it. The project hears about a failure."""
    if not runs_in_worker():
        _perform(op, target, actor, **kwargs)
        return
    transaction.on_commit(lambda: long_op.apply_async(args=[op, str(target.pk), str(actor.pk) if actor else None, kwargs, 0]))


def runs_in_worker() -> bool:
    """Only the simulator works inside the request (local development without a worker, and the tests)."""
    return "test" not in sys.argv and config("DEPLOYMENT_ENGINE", default="fake") != "fake"


def run(op: str, target, actor, **kwargs):
    """Does op on target. Raises what the work raised, or StillWorking when it goes on in the background."""
    if not runs_in_worker():
        return _perform(op, target, actor, **kwargs)
    from celery.exceptions import TimeoutError as CeleryTimeout

    job = long_op.apply_async(args=[op, str(target.pk), str(actor.pk) if actor else None, kwargs, time.time()])
    try:
        answer = job.get(timeout=WAIT_SECONDS)
    except CeleryTimeout as exc:
        raise StillWorking() from exc
    target.refresh_from_db()
    if "error" in answer:
        raise {"locked": EnvironmentLocked, "storage": BackupStorageError}.get(answer["kind"], RuntimeError)(answer["error"])
    return answer["result"]

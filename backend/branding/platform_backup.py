"""
Backs up Runcify's OWN operational database -- every account, project,
subscription, and billing record -- as opposed to everything in
environments/, which backs up *customer* environments. Nothing backed up
the platform's own database before this: if this disk died, the whole
business's records would be gone, not just one customer's app data.

Reuses the same real pg_dump path already proven for customer Postgres
backups (deployment_engine.database_backups, which runs pg_dump via a
matched-version postgres:16-alpine container -- the host's own client
tools 128 against a real Coolify-provisioned postgres:16 with "aborting
because of server version mismatch") and the same storage target the
operator already configured for customer backups
(PlatformConfig.backup_target).
"""

import subprocess
from urllib.parse import quote, urlparse, urlunparse

from decouple import config
from django.conf import settings

from branding.models import PlatformBackupRecord, PlatformConfig
from deployment_engine.database_backups import DatabaseBackupError, _wrap, dump_database, restore_database
from environments.backup_storage import BackupStorageError, checksum, get_backup_storage


def platform_db_url() -> str:
    db = settings.DATABASES["default"]
    if db["ENGINE"] != "django.db.backends.postgresql":
        raise DatabaseBackupError(f"Platform database backup only supports Postgres, not {db['ENGINE']}.")
    user = quote(str(db["USER"]), safe="")
    password = quote(str(db["PASSWORD"]), safe="")
    host = db["HOST"] or "localhost"
    port = db["PORT"] or "5432"
    name = db["NAME"]
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"


def _dump_platform_database(db_url: str) -> bytes:
    """
    deployment_engine.database_backups.dump_database resolves which
    Docker network to run a matched-version pg_dump on by inspecting
    db_url's *hostname* -- correct for a Coolify-managed database, where
    that hostname is the container's own Docker-network name. Runcify's
    own local dev database is instead reached via a host-published port
    (POSTGRES_HOST=localhost, POSTGRES_PORT=55432 -> sass-postgres-1's own
    5432), so that resolution finds nothing and dump_database() silently
    falls back to the host's own pg_dump -- confirmed for real: this host
    has pg_dump 12.x, the container runs postgres:16, and 12.x refuses
    outright ("aborting because of server version mismatch"), the same
    class of bug already fixed for customer backups.

    POSTGRES_DOCKER_CONTAINER (set for a docker-compose dev setup like
    this one) names that container directly -- run the matched-version
    pg_dump on *its* Docker network instead, connecting via its in-network
    hostname:5432 rather than the host-published host:port (which isn't
    reachable from inside another container on that network). A real
    production deployment against a managed Postgres service has no such
    container and leaves this unset, in which case dump_database()'s
    normal host-pg_dump path runs -- the operator is expected to keep
    that host's client tools version-matched to their managed server, the
    normal expectation for any real deploy.
    """
    container_name = config("POSTGRES_DOCKER_CONTAINER", default="")
    if not container_name:
        return dump_database("postgres", db_url)

    completed = subprocess.run(
        ["docker", "inspect", container_name, "--format", "{{range $net, $_ := .NetworkSettings.Networks}}{{$net}}{{end}}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    network = completed.stdout.decode("utf-8", errors="replace").strip()
    if not network:
        raise DatabaseBackupError(f"POSTGRES_DOCKER_CONTAINER={container_name!r} is not a running container.")

    parsed = urlparse(db_url)
    in_network_url = urlunparse(parsed._replace(netloc=f"{parsed.username}:{parsed.password}@{container_name}:5432"))
    completed = subprocess.run(
        [
            "docker", "run", "-i", "--rm", "--network", network, "postgres:16-alpine", "pg_dump",
            "--dbname", in_network_url, "--clean", "--if-exists", "--no-owner", "--no-privileges",
        ],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if completed.returncode != 0:
        raise DatabaseBackupError(f"pg_dump failed: {completed.stderr.decode('utf-8', errors='replace').strip()}")
    return _wrap("postgres", "plain-sql", completed.stdout)


def backup_platform_database() -> PlatformBackupRecord:
    """Real dump-and-store, not a stub -- see module docstring."""
    data = _dump_platform_database(platform_db_url())
    platform = PlatformConfig.objects.first()
    storage = get_backup_storage(platform)
    storage_key, size_bytes = storage.save_platform(data)
    return PlatformBackupRecord.objects.create(storage_key=storage_key, size_bytes=size_bytes, checksum=checksum(data))


def prune_platform_backups(keep: int) -> None:
    """Same "keep the most recent N" rotation as environments.tasks._prune_scheduled_backups."""
    if keep <= 0:
        return
    platform = PlatformConfig.objects.first()
    storage = get_backup_storage(platform)
    for backup in PlatformBackupRecord.objects.order_by("-created_at")[keep:]:
        try:
            storage.delete(backup.storage_key)
        except Exception:  # noqa: BLE001 -- a storage-delete failure must not block the loop
            continue
        backup.delete()


def restore_platform_database(data: bytes) -> None:
    """
    Restores a PlatformBackupRecord's bytes back into Runcify's own live
    database -- DESTRUCTIVE (psql --clean/--if-exists drops and recreates
    every table first, same as any customer Postgres restore). There is
    intentionally no HTTP endpoint for this: it's a deliberate, rare,
    operator-run recovery action (e.g. via `manage.py shell`), not
    something exposed to any UI, given what it can do to the whole
    platform's data if run against the wrong target.
    """
    try:
        restore_database("postgres", platform_db_url(), data, own_database=True)
    except DatabaseBackupError as exc:
        raise BackupStorageError(str(exc)) from exc

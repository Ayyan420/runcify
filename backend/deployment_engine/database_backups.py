import base64
import gzip
import json
import subprocess
from urllib.parse import unquote, urlparse, urlunparse


class DatabaseBackupError(RuntimeError):
    pass


def _run(command: list[str], *, input_data: bytes | None = None) -> bytes:
    try:
        completed = subprocess.run(
            command,
            input=input_data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        )
    except FileNotFoundError as exc:
        raise DatabaseBackupError(f"Required backup tool is not installed: {command[0]}") from exc
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode("utf-8", errors="replace").strip()
        raise DatabaseBackupError(f"{command[0]} failed: {stderr}") from exc
    return completed.stdout


def _wrap(database: str, fmt: str, payload: bytes) -> bytes:
    return json.dumps(
        {
            "version": 1,
            "database": database,
            "format": fmt,
            "payload_b64": base64.b64encode(payload).decode("ascii"),
        }
    ).encode("utf-8")


def _unwrap(data: bytes) -> tuple[str, str, bytes]:
    try:
        envelope = json.loads(data.decode("utf-8"))
        if isinstance(envelope, dict) and "database" in envelope and "format" in envelope and "payload_b64" in envelope:
            return (
                envelope["database"],
                envelope["format"],
                base64.b64decode(envelope["payload_b64"]),
            )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError, UnicodeDecodeError):
        pass

    # Auto-detect raw database dump data if not wrapped in Runcify JSON envelope
    if data.startswith(b"PGDMP"):
        return ("postgres", "postgres-custom-dump", data)
    if data.startswith(b"\x1f\x8b"):
        try:
            decompressed = gzip.decompress(data)
            if decompressed.startswith(b"PGDMP"):
                return ("postgres", "postgres-custom-dump", decompressed)
            return ("postgres", "plain-sql", decompressed)
        except Exception:
            pass
    return ("postgres", "plain-sql", data)


def _mysql_args(url: str) -> list[str]:
    parsed = urlparse(url)
    database = unquote(parsed.path.lstrip("/"))
    args = ["--host", parsed.hostname or "localhost"]
    if parsed.port:
        args.extend(["--port", str(parsed.port)])
    if parsed.username:
        args.extend(["--user", unquote(parsed.username)])
    if parsed.password:
        args.append(f"--password={unquote(parsed.password)}")
    if database:
        args.append(database)
    return args


def _resolve_local_docker_host(db_url: str) -> str:
    """
    Coolify's internal_db_url uses the database container's Docker Compose
    service name as the hostname -- resolvable from other containers on
    Coolify's own "coolify" network, but not from this process's host
    network, where pg_dump/mysql/mongodump actually run. When Coolify
    happens to be running on this same Docker host (true for a local
    install like ours, not for a genuinely remote Coolify server), the
    container's bridge-network IP *is* reachable from the host even
    though its name isn't in the host's DNS -- so resolve the hostname to
    that IP via `docker inspect` and rewrite the URL before connecting.
    Only surfaced by a real Odoo deploy's pre-migration backup, the first
    backup attempted against a Coolify-managed (not FakeEngine) database.
    Falls back to the original URL, unchanged, if that lookup fails --
    e.g. a genuinely remote Coolify server, which needs its own SSH-tunnel
    solution (not built) rather than this local-only shortcut.
    """
    parsed = urlparse(db_url)
    if not parsed.hostname:
        return db_url
    completed = subprocess.run(
        ["docker", "inspect", parsed.hostname, "--format", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    ip = completed.stdout.decode("utf-8", errors="replace").strip()
    if not ip:
        return db_url
    netloc = parsed.netloc.replace(parsed.hostname, ip, 1)
    return urlunparse(parsed._replace(netloc=netloc))


def _resolve_docker_network(hostname: str) -> str | None:
    completed = subprocess.run(
        ["docker", "inspect", hostname, "--format", "{{range $net, $_ := .NetworkSettings.Networks}}{{$net}}{{end}}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    network = completed.stdout.decode("utf-8", errors="replace").strip()
    return network or None


def _run_postgres_tool(tool: str, args: list[str], db_url: str, *, input_data: bytes | None = None, own_database: bool = False) -> bytes:
    """
    Runs pg_dump/psql via a postgres:16-alpine container on the same
    Docker network as the target database (Docker's own DNS there
    resolves db_url's real hostname), rather than whatever pg_dump/psql
    happens to be installed on this host -- confirmed on this host, a
    pg_dump 12.x refuses outright to dump a real Coolify-provisioned
    postgres:16 server ("aborting because of server version mismatch"),
    a hard client/server major-version rule, not a flag to override.
    16-alpine matches what coolify_engine.py's _ensure_database() actually
    provisions. Falls back to the bare host binary + IP-address rewrite
    when this process has no local Docker visibility into the target at
    all (a genuinely remote, non-Coolify-managed database) -- that path
    is unverified against a real mismatched-version server since every
    real backup tested this session had local Docker access.
    """
    parsed = urlparse(db_url)
    network = _resolve_docker_network(parsed.hostname) if parsed.hostname else None
    if not network:
        # psql runs shell commands written in the file it reads. A customer's file may only ever be read inside a container, never by the
        # psql of this machine: that is for the platform's own database.
        if not own_database and tool != "pg_dump":
            raise DatabaseBackupError("This database is not reachable through Docker from here, so the file was not loaded.")
        return _run([tool, *args], input_data=input_data)
    return _run(["docker", "run", "-i", "--rm", "--network", network, "postgres:16-alpine", tool, *args], input_data=input_data)


def dump_database(database: str, db_url: str) -> bytes:
    if database in ("none", "external", "minio", "valkey"):
        return _wrap(database, "none", b"")
    if not db_url:
        raise DatabaseBackupError("This environment has no internal database URL to dump.")

    if database == "postgres":
        payload = _run_postgres_tool("pg_dump", ["--dbname", db_url, "--clean", "--if-exists", "--no-owner", "--no-privileges"], db_url)
        return _wrap(database, "plain-sql", payload)
    db_url = _resolve_local_docker_host(db_url)
    if database in ("mysql", "mariadb"):
        payload = _run(["mysqldump", "--single-transaction", "--routines", "--triggers", *_mysql_args(db_url)])
        return _wrap(database, "plain-sql", payload)
    if database == "mongodb":
        payload = _run(["mongodump", "--uri", db_url, "--archive", "--gzip"])
        return _wrap(database, "mongodb-archive-gzip", payload)
    raise DatabaseBackupError(f"Unsupported database backup type: {database}")


def run_sql(database: str, db_url: str, sql: str) -> None:
    """
    Runs arbitrary customer-supplied SQL against `db_url` -- currently
    used only for ProjectRuntimeConfig.staging_scrub_sql (coolify_engine.
    CoolifyEngine.neutralize's non-Odoo path), immediately after
    restore_data() puts a real production snapshot into a staging/
    development environment. Never call this against a production
    environment's db_url.
    """
    if database not in ("postgres", "mysql", "mariadb"):
        raise DatabaseBackupError(f"staging_scrub_sql isn't supported for database type {database!r}.")
    if not db_url:
        raise DatabaseBackupError("This environment has no internal database URL to run scrub SQL against.")
    payload = sql.encode("utf-8")
    if database == "postgres":
        _run_postgres_tool("psql", [db_url], db_url, input_data=payload)
        return
    db_url = _resolve_local_docker_host(db_url)
    _run(["mysql", *_mysql_args(db_url)], input_data=payload)


def restore_database(database: str, db_url: str, data: bytes, own_database: bool = False) -> None:
    backup_database, fmt, payload = _unwrap(data)
    if backup_database != database:
        raise DatabaseBackupError(f"Backup is for {backup_database}, not {database}.")
    if database in ("none", "external", "minio", "valkey") or fmt == "none":
        return
    if not db_url:
        raise DatabaseBackupError("This environment has no internal database URL to restore into.")

    if database == "postgres" and fmt == "plain-sql":
        _run_postgres_tool("psql", [db_url], db_url, input_data=payload, own_database=own_database)
        return
    if database == "postgres" and fmt in ("postgres-custom-dump", "custom-dump", "pgdump"):
        _run_postgres_tool("pg_restore", ["--clean", "--if-exists", "--no-owner", "--no-privileges", "-d", db_url], db_url, input_data=payload, own_database=own_database)
        return
    db_url = _resolve_local_docker_host(db_url)
    if database in ("mysql", "mariadb") and fmt == "plain-sql":
        _run(["mysql", *_mysql_args(db_url)], input_data=payload)
        return
    if database == "mongodb" and fmt == "mongodb-archive-gzip":
        _run(["mongorestore", "--uri", db_url, "--archive", "--gzip", "--drop"], input_data=payload)
        return
    raise DatabaseBackupError(f"Unsupported restore format {fmt} for {database}.")

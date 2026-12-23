"""
Dump, restore and SQL for the databases the Docker engine creates.

Every command runs with `docker exec` inside the environment's own database
container, which gives three things at once: the client always matches the
server's version, it works the same on a remote server (the engine adds its
own `-H ssh://`), and no password is ever put on a command line.

A restore replaces the database, it does not merge into it. For Postgres the
dump is loaded into a second database first and only swapped in when it loaded
without a real error, so a broken file leaves the running data untouched.
"""

import re

from deployment_engine.database_backups import DatabaseBackupError, _unwrap, _wrap

TIMEOUT = 3600
NOTHING_TO_DUMP = ("none", "external", "minio")

# Messages a healthy dump from another server can cause. Anything else means data or structure is missing.
_HARMLESS = re.compile(
    r'role "[^"]*" does not exist|schema "public" already exists|unrecognized configuration parameter|'
    r"must be owner of|language \"plpgsql\" already exists|no privileges",
    re.I,
)
_ROOT_MYSQL = 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; '
_MONGO_LOGIN = '-u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin'


def _errors(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if re.search(r"\b(ERROR|FATAL):", line) and not _HARMLESS.search(line)]


class DatabaseTools:
    """`run(args, input)` executes one command in the database container and returns a CompletedProcess."""

    def __init__(self, engine: str, name: str, run):
        self.engine, self.name, self._run = engine, name, run

    def _ok(self, args, data=None, what="command") -> bytes:
        done = self._run(args, data)
        if done.returncode != 0:
            raise DatabaseBackupError(f"The {self.engine} {what} failed: {done.stderr.decode('utf-8', 'replace').strip()[-1500:]}")
        return done.stdout

    # -- dump --------------------------------------------------------------

    def dump(self) -> bytes:
        if self.engine == "postgres":
            sql = self._ok(["pg_dump", "-U", "app", "-d", self.name, "--clean", "--if-exists", "--no-owner", "--no-privileges"], what="dump")
            return _wrap("postgres", "plain-sql", sql)
        if self.engine in ("mysql", "mariadb"):
            tool = "$(command -v mariadb-dump || command -v mysqldump)"
            sql = self._ok(["sh", "-c", f'{_ROOT_MYSQL}exec {tool} -uroot --single-transaction --routines --triggers --events "$1"', "sh", self.name], what="dump")
            return _wrap(self.engine, "plain-sql", sql)
        if self.engine == "mongodb":
            return _wrap("mongodb", "mongodb-archive-gzip", self._ok(["sh", "-c", f"exec mongodump --quiet {_MONGO_LOGIN} --archive --gzip"], what="dump"))
        if self.engine == "valkey":
            self._ok(["valkey-cli", "save"], what="save")
            return _wrap("valkey", "rdb", self._ok(["cat", "/data/dump.rdb"], what="dump"))
        return _wrap(self.engine, "none", b"")

    # -- restore -----------------------------------------------------------

    def restore(self, data: bytes, before_swap: str = "") -> None:
        kind, fmt, payload = _unwrap(data)
        family = ("mysql", "mariadb")
        plain_file = fmt == "plain-sql" and not data.lstrip()[:1] == b"{"  # a bare .sql file does not say which database wrote it
        if kind != self.engine and not plain_file and not {kind, self.engine} <= set(family):
            raise DatabaseBackupError(f"This backup is for {kind}, not {self.engine}.")
        if fmt == "none" or self.engine in NOTHING_TO_DUMP:
            return
        if self.engine == "postgres":
            self._restore_postgres(fmt, payload, before_swap)
        elif self.engine in family:
            client = "$(command -v mariadb || command -v mysql)"
            quoted = self.name.replace("`", "")
            self._ok(["sh", "-c", f'{_ROOT_MYSQL}exec {client} -uroot -e "DROP DATABASE IF EXISTS \\`$1\\`; CREATE DATABASE \\`$1\\`"', "sh", quoted], what="restore")
            self._ok(["sh", "-c", f'{_ROOT_MYSQL}exec {client} -uroot "$1"', "sh", quoted], payload, what="restore")
        elif self.engine == "mongodb":
            self._ok(["sh", "-c", f"exec mongorestore --quiet {_MONGO_LOGIN} --archive --gzip --drop --nsExclude 'admin.*' --nsExclude 'config.*'"], payload, what="restore")
        elif self.engine == "valkey":
            self._ok(["sh", "-c", "cat > /data/restore.rdb && valkey-check-rdb /data/restore.rdb >/dev/null"], payload, what="restore")
            self._ok(["valkey-cli", "config", "set", "save", ""], what="restore")
            # It exits without saving and Docker starts it again, now with the restored file.
            self._run(["sh", "-c", "mv /data/restore.rdb /data/dump.rdb && valkey-cli shutdown nosave"], None)

    def _psql(self, database: str, sql: str | bytes, stop=True):
        flags = ["-v", "ON_ERROR_STOP=1"] if stop else []
        return self._run(["psql", "-X", "-q", "-U", "app", "-d", database, *flags], sql.encode() if isinstance(sql, str) else sql)

    def _admin(self, sql: str) -> None:
        done = self._psql("postgres", sql)
        if done.returncode != 0:
            raise DatabaseBackupError(f"The postgres restore failed: {done.stderr.decode('utf-8', 'replace').strip()[-800:]}")

    def _restore_postgres(self, fmt: str, payload: bytes, before_swap: str) -> None:
        live, fresh, old = self.name, f"{self.name}_restore", f"{self.name}_old"
        self._admin(f'DROP DATABASE IF EXISTS "{fresh}" WITH (FORCE);\nDROP DATABASE IF EXISTS "{old}" WITH (FORCE);\nCREATE DATABASE "{fresh}" TEMPLATE template0;')
        try:
            if fmt == "plain-sql":
                done = self._psql(fresh, payload, stop=False)
            else:
                done = self._run(["pg_restore", "-U", "app", "-d", fresh, "--no-owner", "--no-privileges"], payload)
            text = done.stderr.decode("utf-8", "replace")
            problems = _errors(text)
            # psql exits 0 even when statements failed; pg_restore exits 1 for harmless ones too. The messages decide.
            if problems or (done.returncode not in (0, 1)):
                raise DatabaseBackupError("The file did not load cleanly, so the running database was not changed. First problem: " + (problems[0] if problems else text.strip()[-500:]))
            if before_swap:
                self._psql(fresh, before_swap, stop=False)
            self._swap(live, fresh, old)
        except Exception:
            self._psql("postgres", f'DROP DATABASE IF EXISTS "{fresh}" WITH (FORCE);')
            raise
        self._psql("postgres", f'DROP DATABASE IF EXISTS "{old}" WITH (FORCE);')

    def _swap(self, live: str, fresh: str, old: str) -> None:
        kick = f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('{live}', '{fresh}') AND pid <> pg_backend_pid();"
        try:
            # No new connections while the names change, or an app that reconnects at once would block the rename.
            self._admin(f'ALTER DATABASE "{live}" WITH ALLOW_CONNECTIONS false;\n{kick}\nSELECT pg_sleep(0.3);\n'
                        f'BEGIN;\nALTER DATABASE "{live}" RENAME TO "{old}";\nALTER DATABASE "{fresh}" RENAME TO "{live}";\nCOMMIT;')
        except DatabaseBackupError:
            self._psql("postgres", f'ALTER DATABASE "{live}" WITH ALLOW_CONNECTIONS true;')
            raise

    # -- sql ---------------------------------------------------------------

    def sql(self, statement: str) -> None:
        if self.engine == "postgres":
            done = self._psql(self.name, statement)
        elif self.engine in ("mysql", "mariadb"):
            done = self._run(["sh", "-c", f'{_ROOT_MYSQL}exec $(command -v mariadb || command -v mysql) -uroot "$1"', "sh", self.name], statement.encode())
        else:
            raise DatabaseBackupError(f"SQL cannot run on a {self.engine} database.")
        if done.returncode != 0:
            raise DatabaseBackupError(f"The SQL failed: {done.stderr.decode('utf-8', 'replace').strip()[-1000:]}")

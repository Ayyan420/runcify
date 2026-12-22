"""
In-memory-*looking* deployment engine for local development and tests --
see docs/dev/02-local-dev-setup.md. Simulates deploy/stop/inspect without
touching a real Docker daemon or Coolify, so the business logic above the
adapter (locking, quota checks, status transitions) can be exercised and
tested in isolation.

State is backed by Django's cache (Valkey, see runcify/settings.py
CACHES), not a plain module-level dict -- a plain dict lives in one
process's memory only, and deploy() runs inside the Celery worker process
while inspect()/get_metrics() are called from the Django API server
process. A local dict silently "forgets" every deploy as far as the API
process is concerned; this was caught by testing metrics through the real
API after a real deploy, not by inspection. Valkey is reachable from both
processes, so state set by one is visible to the other.

Never used against real customer traffic -- install/04-deployment-engine-
setup.md switches DEPLOYMENT_ENGINE=coolify for that.
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone

from django.core.cache import cache

import docker
from docker.errors import NotFound

from deployment_engine.adapter import (
    DeploymentHandle,
    EnvironmentMetrics,
    EnvironmentStatus,
    LogLine,
    MetricPoint,
    ShellResult,
    ShellTarget,
    SlowRoute,
)

_STATE_TIMEOUT = 60 * 60 * 24  # 24h -- plenty for a local dev session

_LOG_TEMPLATES = [
    ("info", "worker-1: request GET /api/health completed in {ms}ms"),
    ("info", "worker-2: request POST /api/orders completed in {ms}ms"),
    ("info", "scheduler: cron job 'cleanup_sessions' finished"),
    ("warning", "worker-1: slow query detected ({ms}ms) on orders table"),
    ("warning", "cache: connection pool at 80% capacity"),
    ("error", "worker-3: unhandled exception in request handler (traceback omitted)"),
    ("info", "healthcheck: /healthz -> 200 OK"),
]

_SLOW_ROUTE_TEMPLATES = [
    "/api/orders",
    "/api/orders/{id}",
    "/api/customers/search",
    "/api/reports/monthly",
    "/api/auth/login",
    "/static/bundle.js",
    "/api/webhooks/inbound",
]

# docs/dev/19-restricted-shell.md: a real, isolated container per
# environment for the SSH gateway to exec a genuine interactive shell
# into. The restricted `app` user is baked into _SHELL_SANDBOX_IMAGE at
# build time (see _ensure_sandbox_image), not created at container start
# -- useradd needs to lock and rewrite /etc/shadow, which needs
# CAP_CHOWN/CAP_DAC_OVERRIDE, and this sandbox runs with --cap-drop=ALL.
# Baking the user in at build time (a normal, non-restricted `docker
# build`) means the restricted container never needs any capability at
# all, root included -- confirmed by reproducing the useradd failure
# directly against a --cap-drop=ALL container during this session before
# switching to this approach.
_SHELL_SANDBOX_IMAGE = "runcify-shell-sandbox:latest"
_SHELL_SANDBOX_USER = "app"
_SHELL_SANDBOX_UID = 10001
_SHELL_SANDBOX_DOCKERFILE = f"""
FROM debian:stable-slim
RUN useradd -m -u {_SHELL_SANDBOX_UID} -s /bin/bash {_SHELL_SANDBOX_USER}
""".encode()


def _shell_container_name(environment) -> str:
    return f"runcify-shell-{environment.id}"


def _ensure_sandbox_image(client) -> None:
    import subprocess

    try:
        client.images.get(_SHELL_SANDBOX_IMAGE)
        return
    except NotFound:
        pass
    # Shelling out to the `docker` CLI here, not docker-py's images.build()
    # -- the SDK's build() unconditionally calls the configured Docker
    # credential store to assemble registry auth headers even for a
    # same-machine build with no registry push, and a broken/absent
    # `docker-credential-desktop` helper (as on this machine) makes every
    # SDK build call fail outright. The CLI doesn't hit that path.
    subprocess.run(
        ["docker", "build", "-t", _SHELL_SANDBOX_IMAGE, "-f", "-", "."],
        input=_SHELL_SANDBOX_DOCKERFILE,
        capture_output=True,
        check=True,
    )


def _seed_for(environment) -> int:
    return int(hashlib.sha256(str(environment.id).encode()).hexdigest(), 16)


def _cache_key(environment) -> str:
    return f"fake-engine:{environment.id}"


def _get_state(environment) -> dict:
    return cache.get(_cache_key(environment)) or {}


def _set_state(environment, **updates) -> dict:
    state = _get_state(environment)
    state.update(updates)
    cache.set(_cache_key(environment), state, timeout=_STATE_TIMEOUT)
    return state


def _ram_limit_mb(environment, plan) -> int:
    if not plan:
        return 1024
    return plan.production_ram_mb if environment.kind == "production" else plan.staging_ram_mb


class FakeEngine:
    def _ensure_database(self, environment) -> None:
        database = environment.project.database
        if database in ("none", "external", "minio") or environment.db_ref:
            return
        slug = str(environment.id).replace("-", "")
        db_name = f"{environment.project.name.lower().replace(' ', '_')}_{environment.kind}_{slug[:8]}"
        if database == "mongodb":
            db_url = f"mongodb://app:fake-password@fake-mongodb-{slug[:8]}:27017/{db_name}"
        elif database == "valkey":
            db_url = f"redis://fake-valkey-{slug[:8]}:6379/0"
        elif database in ("mysql", "mariadb"):
            db_url = f"mysql://app:fake-password@fake-{database}-{slug[:8]}:3306/{db_name}"
        else:
            db_url = f"postgres://app:fake-password@fake-postgres-{slug[:8]}:5432/{db_name}"
        environment.db_ref = f"fake-{database}-{environment.id}"
        environment.db_url = db_url
        environment.save(update_fields=["db_ref", "db_url"])

    def deploy(self, environment, commit_sha: str) -> DeploymentHandle:
        self._ensure_database(environment)
        image_ref = f"fake-registry/{environment.project.name}:{commit_sha[:7]}"
        container_ref = f"fake-container-{environment.id}"
        runtime = getattr(environment.project, "runtime_config", None)
        _set_state(
            environment,
            running=True,
            image_ref=image_ref,
            database=environment.project.database,
            db_ref=environment.db_ref,
            app_port=getattr(runtime, "app_port", 8000),
            health_check_path=getattr(runtime, "health_check_path", "/"),
        )
        return DeploymentHandle(image_ref=image_ref, container_ref=container_ref)

    def wait_for_deploy(self, environment, resume_token: str) -> DeploymentHandle:
        # FakeEngine's deploy() is synchronous and never raises
        # DeploymentStillBuilding, so this is never reached in practice --
        # kept only to satisfy the DeploymentEngine interface.
        return DeploymentHandle(image_ref=resume_token, container_ref=f"fake-container-{environment.id}")

    def stop(self, environment) -> None:
        _set_state(environment, running=False)

    def resume(self, environment) -> None:
        _set_state(environment, running=True)

    def net_bytes(self, environment):
        return None  # the simulator has no traffic, so nothing is ever put to sleep

    def inspect(self, environment) -> EnvironmentStatus:
        state = _get_state(environment)
        return EnvironmentStatus(
            running=state.get("running", False),
            healthy=state.get("running", False),
            container_ref=f"fake-container-{environment.id}",
            detail="simulated by FakeEngine",
        )

    def stream_logs(self, environment, since=None):
        if not _get_state(environment).get("running"):
            return
        now = datetime.now(timezone.utc)
        seed = _seed_for(environment)
        # Spread ~80 synthetic lines across the last 48h so a date-range
        # filter on the Logs tab has something real to narrow down --
        # a handful of lines all timestamped "now" can't demonstrate that.
        for i in range(80):
            offset_minutes = (seed >> (i % 20)) % (48 * 60)
            ts = now - timedelta(minutes=offset_minutes)
            if since and ts < since:
                continue
            level, template = _LOG_TEMPLATES[(seed + i) % len(_LOG_TEMPLATES)]
            text = template.format(ms=80 + ((seed + i * 7) % 900))
            yield LogLine(timestamp=ts, text=text, level=level)

    def get_metrics(self, environment) -> EnvironmentMetrics:
        # Deterministic-but-varied per environment (seeded off its id) so
        # the Monitor tab looks like real, distinct usage across
        # environments rather than identical random noise on every call.
        seed = _seed_for(environment)
        plan = getattr(getattr(environment.project, "subscription", None), "plan", None)
        ram_limit = _ram_limit_mb(environment, plan)
        disk_limit = plan.storage_gb if plan else 10
        if not _get_state(environment).get("running"):
            return EnvironmentMetrics(0, 0, ram_limit, 0, disk_limit, 0, 0, 0, 0, 0, 0)
        return EnvironmentMetrics(
            cpu_percent=round(10 + (seed % 40), 1),
            ram_used_mb=int(ram_limit * (0.35 + (seed % 30) / 100)),
            ram_limit_mb=ram_limit,
            disk_used_gb=round(disk_limit * (0.2 + (seed % 40) / 100), 1),
            disk_limit_gb=disk_limit,
            requests_per_minute=round(2 + (seed % 200) / 10, 1),
            avg_response_ms=round(80 + (seed % 300), 0),
            error_rate_percent=round((seed % 30) / 10, 2),
            uptime_seconds=(seed % 500000),
            log_error_count_24h=(seed % 12),
            log_warning_count_24h=(seed % 45),
        )

    def get_metrics_history(self, environment, hours: int) -> list[MetricPoint]:
        seed = _seed_for(environment)
        plan = getattr(getattr(environment.project, "subscription", None), "plan", None)
        ram_limit = _ram_limit_mb(environment, plan)
        if not _get_state(environment).get("running"):
            return []

        now = datetime.now(timezone.utc)
        buckets = min(48, max(12, hours))  # cap the point count so the chart stays legible
        step = timedelta(hours=hours) / buckets
        points = []
        for i in range(buckets):
            ts = now - step * (buckets - i)
            wobble = (seed >> (i % 16)) % 25
            points.append(
                MetricPoint(
                    timestamp=ts,
                    cpu_percent=round(15 + wobble + (5 if i % 7 == 0 else 0), 1),
                    ram_used_mb=int(ram_limit * (0.3 + wobble / 100)),
                    requests_per_minute=round(3 + wobble / 2, 1),
                    disk_read_kbps=round(20 + wobble * 4, 1),
                    disk_write_kbps=round(40 + wobble * 6, 1),
                )
            )
        return points

    def get_slow_routes(self, environment, hours: int) -> list[SlowRoute]:
        seed = _seed_for(environment)
        if not _get_state(environment).get("running"):
            return []
        routes = []
        for i, path in enumerate(_SLOW_ROUTE_TEMPLATES):
            routes.append(
                SlowRoute(
                    path=path,
                    avg_ms=round(200 + ((seed >> i) % 2000), 0),
                    call_count=50 + ((seed >> (i + 3)) % 5000),
                )
            )
        return sorted(routes, key=lambda r: r.avg_ms, reverse=True)

    def shell_target(self, environment) -> ShellTarget:
        """
        Lazily creates (or reuses) a real, isolated sandbox container for
        this environment and returns it as the SSH gateway's exec target.
        Docker, not this method, is the source of truth for whether the
        container exists -- state in Django's cache is a hint, never
        trusted alone, so a cache flush can't cause a duplicate-name
        create failure or a silently stale reference.
        """
        client = docker.from_env()
        _ensure_sandbox_image(client)
        name = _shell_container_name(environment)
        try:
            container = client.containers.get(name)
            if container.status != "running":
                container.start()
        except NotFound:
            # Deliberately never installing sudo in the image is the actual
            # enforcement mechanism: `sudo anything` fails with "command
            # not found", not just a permission error a curious user might
            # try to work around.
            client.containers.run(
                _SHELL_SANDBOX_IMAGE,
                name=name,
                command="sleep infinity",
                detach=True,
                network_mode="none",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                mem_limit="128m",
                pids_limit=64,
                labels={"runcify.environment_id": str(environment.id), "runcify.role": "shell-sandbox"},
            )
        return ShellTarget(container_ref=name, exec_user=_SHELL_SANDBOX_USER)

    def teardown_shell_target(self, environment) -> None:
        client = docker.from_env()
        try:
            client.containers.get(_shell_container_name(environment)).remove(force=True)
        except NotFound:
            pass

    def set_secrets(self, environment, secrets: dict[str, str]) -> None:
        _set_state(environment, secrets=secrets)

    def delete(self, environment) -> None:
        cache.delete(_cache_key(environment))
        self.teardown_shell_target(environment)

    def dump_data(self, environment) -> bytes:
        state = _get_state(environment)
        snapshot = {
            "environment_id": str(environment.id),
            "project_id": str(environment.project_id),
            "stack": environment.project.stack,
            "kind": environment.kind,
            "branch": environment.branch,
            "database": environment.project.database,
            "db_ref": environment.db_ref,
            "image_ref": state.get("image_ref", ""),
            "dumped_at": datetime.now(timezone.utc).isoformat(),
            "note": "FakeEngine snapshot -- a real engine pg_dumps the DB and tars the filestore here.",
        }
        return json.dumps(snapshot, indent=2).encode("utf-8")

    def restore_data(self, environment, data: bytes) -> None:
        try:
            snapshot = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            snapshot = {"note": "non-JSON payload restored as opaque bytes"}
        _set_state(environment, running=True, restored_from=snapshot)

    def update_modules(self, environment, modules: list[str]) -> ShellResult:
        if environment.project.stack != "odoo":
            return ShellResult(output="update_modules is only meaningful for the odoo stack", exit_code=1)
        if not modules:
            return ShellResult(output="no modules specified, nothing to update", exit_code=0)
        module_list = ",".join(modules)
        _set_state(environment, last_module_update=module_list)
        return ShellResult(
            output=f"odoo -u {module_list} --stop-after-init\nsimulated: modules updated cleanly",
            exit_code=0,
        )

    def set_maintenance_mode(self, environment, enabled: bool) -> None:
        _set_state(environment, maintenance_mode=enabled)

    def neutralize(self, environment) -> ShellResult | None:
        if environment.project.stack == "odoo":
            _set_state(environment, neutralized=True)
            return ShellResult(output="simulated: database.is_neutralized set", exit_code=0)
        scrub_sql = getattr(getattr(environment.project, "runtime_config", None), "staging_scrub_sql", "") or ""
        if not scrub_sql.strip():
            return None
        _set_state(environment, staging_scrub_sql_applied=True)
        return ShellResult(output="simulated: staging_scrub_sql applied", exit_code=0)

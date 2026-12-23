"""
docs/dev/05-deployment-engine-adapter.md: the one interface all deployment
logic talks to. Nothing outside this module calls Coolify's API (or any
future engine's API) directly -- see that doc for why.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Iterator, Protocol


@dataclass
class EnvironmentStatus:
    running: bool
    healthy: bool
    container_ref: str
    detail: str = ""


@dataclass
class LogLine:
    timestamp: datetime
    text: str
    level: str = "info"  # info | warning | error -- lets the UI filter/color by severity


@dataclass
class DeploymentHandle:
    image_ref: str
    container_ref: str


class DeploymentStillBuilding(RuntimeError):
    """
    Raised by an engine's deploy() when its own wait/timeout window elapsed
    before the build reported a terminal status -- a slow build (large
    image pull, cold cache) is not the same as a failed one, and must not
    be reported to the customer as "failed". `resume_token` is whatever the
    engine needs to check on this same build again later (e.g. Coolify's
    deployment_uuid) via wait_for_deploy(), instead of re-triggering a
    brand new deploy.
    """

    def __init__(self, message: str, resume_token: str):
        super().__init__(message)
        self.resume_token = resume_token


@dataclass
class EnvironmentMetrics:
    """
    docs/dev/09-monitoring-logging.md's Monitor tab, in adapter form. Real
    numbers come from Prometheus once install/06-monitoring-stack-setup.md
    is done; FakeEngine returns plausible demo numbers for local dev, same
    spirit as it already does for stream_logs().
    """

    cpu_percent: float
    ram_used_mb: int
    ram_limit_mb: int
    disk_used_gb: float
    disk_limit_gb: int
    requests_per_minute: float
    avg_response_ms: float
    error_rate_percent: float
    uptime_seconds: int
    log_error_count_24h: int
    log_warning_count_24h: int


@dataclass
class MetricPoint:
    """One bucket of a time-series -- what powers the Monitor tab's trend chart."""

    timestamp: datetime
    cpu_percent: float
    ram_used_mb: int
    requests_per_minute: float
    disk_read_kbps: float
    disk_write_kbps: float


@dataclass
class SlowRoute:
    path: str
    avg_ms: float
    call_count: int


@dataclass
class ShellResult:
    output: str
    exit_code: int


@dataclass
class ShellTarget:
    """
    docs/dev/19-restricted-shell.md: what environments/sshd.py's SSH
    gateway execs into for a real interactive session -- a container ref
    plus the non-root, no-sudo user inside it to run as. Never a host
    shell, and never the credentials/network the container's own app
    process runs with -- this is a sibling exec target for the operator's
    shell session, isolated with --cap-drop=ALL and no host mounts.
    """

    container_ref: str
    exec_user: str
    docker_args: tuple[str, ...] = ()  # how to reach the Docker of the server it runs on, e.g. ("-H", "ssh://...")
    env: dict | None = None  # the environment that carries that server's SSH key

    def command(self, run: str = "") -> list[str]:
        """The docker command for a terminal, or for one command. Small images have no bash, so it falls back to sh."""
        shell = 'if command -v bash >/dev/null 2>&1; then exec bash -l "$@"; else exec sh "$@"; fi'
        return ["docker", *self.docker_args, "exec", "-it", "-e", "TERM=xterm-256color", "-u", self.exec_user, self.container_ref, "sh", "-c", shell, "sh", *(["-c", run] if run else [])]


class DeploymentEngine(Protocol):
    def deploy(self, environment, commit_sha: str) -> DeploymentHandle: ...

    def wait_for_deploy(self, environment, resume_token: str) -> DeploymentHandle:
        """
        Resume waiting on a build already in progress, identified by a
        prior DeploymentStillBuilding's resume_token. Must not trigger a
        new deploy. May itself raise DeploymentStillBuilding again if the
        build is still not done.
        """
        ...

    def stop(self, environment) -> None: ...

    def resume(self, environment) -> None:
        """Start a stopped environment again with the image it already has. No build."""
        ...

    def net_bytes(self, environment) -> int | None:
        """Total network bytes seen by the environment, or None if the engine cannot tell (then it is never put to sleep)."""
        ...

    def inspect(self, environment) -> EnvironmentStatus: ...

    def stream_logs(self, environment, since: datetime | None) -> Iterator[LogLine]: ...

    def get_metrics(self, environment) -> EnvironmentMetrics: ...

    def get_metrics_history(self, environment, hours: int) -> list[MetricPoint]: ...

    def get_slow_routes(self, environment, hours: int) -> list[SlowRoute]: ...

    def shell_target(self, environment) -> ShellTarget:
        """
        docs/dev/19-restricted-shell.md: returns the container to `docker
        exec` into (creating a dedicated sandbox container lazily, for
        engines that need to) plus the restricted non-root user to run as.
        The SSH gateway (environments/sshd.py) is the only caller -- it
        already checked role-based authorization before reaching this.
        """
        ...

    def teardown_shell_target(self, environment) -> None:
        """Remove this environment's shell sandbox, if one exists. Called on environment deletion."""
        ...

    def set_secrets(self, environment, secrets: dict[str, str]) -> None: ...

    def delete(self, environment) -> None: ...

    def dump_data(self, environment) -> bytes:
        """
        docs/dev/06-odoo-pipeline.md + dev/16-backup-schedules.md: a
        consistent DB+filestore snapshot of this one environment, as raw
        bytes ready to hand to environments/backup_storage.py. For a
        Postgres-backed stack this is a pg_dump (+ tar of the filestore for
        Odoo); the exact shape is engine-specific, callers only ever see bytes.
        """
        ...

    def restore_data(self, environment, data: bytes) -> None:
        """Inverse of dump_data() -- restores a previously-dumped snapshot into this environment."""
        ...

    def update_modules(self, environment, modules: list[str]) -> ShellResult:
        """
        docs/dev/06-odoo-pipeline.md's targeted module update step (never a
        blind `-u all`). Only meaningful for the Odoo stack; other stacks'
        pipelines never call this. Distinct from run_shell_command() -- this
        is an internal orchestration call, not subject to the customer-
        facing restricted-shell allowlist.
        """
        ...

    def set_maintenance_mode(self, environment, enabled: bool) -> None:
        """Toggle the environment's maintenance window for the duration of a module update."""
        ...

    def neutralize(self, environment) -> ShellResult | None:
        """
        docs/dev/20-staging-refresh.md's "neutralize" step -- called after
        restore_data() puts a real production snapshot into a non-production
        environment, so nothing copied in from production can fire for real.
        Odoo has an actual built-in mechanism for this (`odoo neutralize`
        -- confirmed real: it sets ir_config_parameter's
        "database.is_neutralized" flag, which Odoo's own payment/mail/iap
        modules check before doing anything real, and deactivates
        non-essential ir.cron jobs). Other stacks have no such built-in
        mechanism -- Runcify has no generic way to know what an arbitrary
        app's own database schema considers "a real secret" or "a live
        integration", so nothing is scrubbed there by default; those
        stacks get RUNCIFY_ENVIRONMENT_KIND (see coolify_engine.py's
        _builtin_env) so the app itself can self-neutralize if it chooses
        to check it, plus an explicit opt-in (ProjectRuntimeConfig.
        staging_scrub_sql) for raw SQL the customer wants run against
        their own staging/development database on every refresh. Returns
        None where nothing is configured/applicable.
        """
        return None


def get_engine() -> DeploymentEngine:
    """
    Single place that decides which engine backs the platform. Local dev
    uses the in-memory FakeEngine (docs/dev/02-local-dev-setup.md); a real
    deploy uses DockerEngine (DEPLOYMENT_ENGINE=docker, no third-party
    platform needed) or the legacy CoolifyEngine (COOLIFY_API_URL/TOKEN set).

    `manage.py test` always gets FakeEngine regardless of .env's
    DEPLOYMENT_ENGINE -- same reasoning as runcify/settings.py's CACHES
    isolating LocMemCache during tests: a developer's .env legitimately
    points at a real Coolify instance while manually testing the running
    dev server, and the test suite must not silently inherit that and
    start hitting real infrastructure (confirmed: it does, and fails with
    real Coolify errors like "Server not found" / "no internal database
    URL to dump" that have nothing to do with what the test is asserting).
    """
    import sys

    from decouple import config

    engine = config("DEPLOYMENT_ENGINE", default="fake")
    if "test" not in sys.argv and engine == "docker":
        from deployment_engine.remote import WorkerEngine, use_worker

        if use_worker():
            return WorkerEngine()
        from deployment_engine.docker_engine import DockerEngine

        return DockerEngine()
    if "test" not in sys.argv and engine == "coolify":
        from deployment_engine.coolify_engine import CoolifyEngine

        return CoolifyEngine()
    from deployment_engine.fake_engine import FakeEngine

    return FakeEngine()

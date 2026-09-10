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


class DeploymentEngine(Protocol):
    def deploy(self, environment, commit_sha: str) -> DeploymentHandle: ...

    def stop(self, environment) -> None: ...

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
        Only meaningful for the Odoo stack, which has an actual mechanism
        for this (Odoo's own built-in `odoo neutralize` CLI command --
        confirmed real: it sets ir_config_parameter's
        "database.is_neutralized" flag, which Odoo's own payment/mail/iap
        modules check before doing anything real, and deactivates
        non-essential ir.cron jobs). Other stacks have no equivalent --
        Runcify has no generic way to know what an arbitrary app's own
        database schema considers "a real secret" or "a live integration",
        so it does not pretend to neutralize anything for them; those
        stacks get RUNCIFY_ENVIRONMENT_KIND (see coolify_engine.py's
        _builtin_env) so the app itself can self-neutralize if it chooses
        to check it. Returns None where neutralization isn't applicable.
        """
        return None


def get_engine() -> DeploymentEngine:
    """
    Single place that decides which engine backs the platform. Local dev
    uses the in-memory FakeEngine (docs/dev/02-local-dev-setup.md); a real
    deploy uses CoolifyEngine once install/04-deployment-engine-setup.md
    has been completed and COOLIFY_API_URL/TOKEN are set.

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

    if "test" not in sys.argv and config("DEPLOYMENT_ENGINE", default="fake") == "coolify":
        from deployment_engine.coolify_engine import CoolifyEngine

        return CoolifyEngine()
    from deployment_engine.fake_engine import FakeEngine

    return FakeEngine()

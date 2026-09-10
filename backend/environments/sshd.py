"""
Real SSH gateway for restricted shell access -- docs/dev/19-restricted-
shell.md. This replaces the old allow-listed single-command HTTP endpoint
with an actual `ssh` front door: a customer runs `ssh env-<id>@host -p
port` from their own terminal and gets a genuine interactive bash session,
non-root, no sudo, inside a container isolated from the host and from
every other tenant.

Run with `manage.py runsshd`. Deliberately a separate long-running process
from the Django/Gunicorn API workers and the Celery worker -- it owns a
listening socket and per-session subprocesses, neither of which belong in
a request/response or task-queue process model.
"""

import asyncio
import fcntl
import os
import pty
import struct
import termios
from datetime import datetime, timezone
from pathlib import Path

import asyncssh
from asgiref.sync import sync_to_async
from django.conf import settings

from accounts.models import SSHPublicKey
from audit.models import record
from deployment_engine.adapter import get_engine
from environments.models import Environment
from environments.views import _can_shell

HOST_KEY_DIR = Path(settings.BASE_DIR) / ".runtime"
HOST_KEY_PATH = HOST_KEY_DIR / "ssh_host_key"


def _ensure_host_key() -> Path:
    HOST_KEY_DIR.mkdir(parents=True, exist_ok=True)
    if not HOST_KEY_PATH.exists():
        key = asyncssh.generate_private_key("ssh-ed25519")
        key.write_private_key(HOST_KEY_PATH)
        HOST_KEY_PATH.chmod(0o600)
    return HOST_KEY_PATH


def _parse_target_environment_id(username: str) -> str | None:
    if not username.startswith("env-"):
        return None
    return username[len("env-") :]


async def _resolve_authorized_session(username: str, fingerprint: str):
    """
    Returns (user, environment) if `fingerprint` belongs to a registered
    key whose owner is authorized (per the *same* role rule the HTTP API
    enforces -- environments.views._can_shell) for the environment named
    by `username`, else None. One function, one trip through the role
    logic, used by both the API's "can I connect" preview and this
    gateway's actual auth decision.
    """
    environment_id = _parse_target_environment_id(username)
    if not environment_id:
        return None

    ssh_key = await SSHPublicKey.objects.select_related("user").filter(fingerprint=fingerprint).afirst()
    if not ssh_key:
        return None

    try:
        environment = await Environment.objects.select_related("project__workspace").aget(pk=environment_id)
    except (Environment.DoesNotExist, ValueError):
        return None

    authorized = await sync_to_async(_can_shell)(ssh_key.user, environment)
    if not authorized:
        return None

    ssh_key.last_used_at = datetime.now(timezone.utc)
    await sync_to_async(ssh_key.save)(update_fields=["last_used_at"])
    return ssh_key.user, environment


class RestrictedShellServer(asyncssh.SSHServer):
    def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
        self._conn = conn

    def begin_auth(self, username: str) -> bool:
        return True  # no auth methods succeed without this returning True -- publickey only, no password/none-auth

    def public_key_auth_supported(self) -> bool:
        return True

    async def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        fingerprint = key.get_fingerprint("sha256")
        resolved = await _resolve_authorized_session(username, fingerprint)
        if not resolved:
            return False
        user, environment = resolved
        self._conn.set_extra_info(runcify_user=user, runcify_environment=environment)
        return True


def _set_pty_size(fd: int, term_size: tuple[int, int, int, int]) -> None:
    cols, rows, xpix, ypix = term_size
    if not cols or not rows:
        cols, rows, xpix, ypix = 80, 24, 0, 0
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, xpix, ypix))


async def _handle_process(process: asyncssh.SSHServerProcess) -> None:
    user = process.get_extra_info("runcify_user")
    environment = process.get_extra_info("runcify_environment")
    started_at = datetime.now(timezone.utc)
    peername = process.get_extra_info("peername")
    client_ip = peername[0] if peername else ""

    try:
        target = await sync_to_async(get_engine().shell_target)(environment)
    except Exception as exc:  # noqa: BLE001 -- surfaced to the customer's terminal, not swallowed
        process.stderr.write(f"runcify: could not prepare shell sandbox: {exc}\r\n".encode())
        process.exit(1)
        return

    master_fd, slave_fd = pty.openpty()
    _set_pty_size(slave_fd, process.term_size)

    exec_command = ["docker", "exec", "-it", "-u", target.exec_user, target.container_ref, "bash"]
    if process.command:
        exec_command += ["-lc", process.command]
    else:
        exec_command += ["-l"]

    child = await asyncio.create_subprocess_exec(
        *exec_command,
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        start_new_session=True,
    )
    os.close(slave_fd)

    stdout_fd = os.dup(master_fd)
    stdin_fd = os.dup(master_fd)
    await process.redirect(stdin=stdin_fd, stdout=stdout_fd)

    exit_status = await child.wait()
    os.close(master_fd)
    process.exit(exit_status)

    ended_at = datetime.now(timezone.utc)
    await sync_to_async(record)(
        "environment.shell_session",
        environment,
        actor=user,
        user_email=user.email,
        ip=client_ip,
        started_at=started_at.isoformat(),
        ended_at=ended_at.isoformat(),
        duration_seconds=round((ended_at - started_at).total_seconds(), 1),
    )


async def run_server(host: str | None = None, port: int | None = None) -> None:
    host = host or settings.SSH_GATEWAY_HOST
    port = port or settings.SSH_GATEWAY_PORT
    host_key = _ensure_host_key()

    await asyncssh.create_server(
        RestrictedShellServer,
        host,
        port,
        server_host_keys=[str(host_key)],
        process_factory=_handle_process,
        encoding=None,
    )
    await asyncio.Event().wait()  # serve forever

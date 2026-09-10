"""
Embedded browser-terminal gateway for the dashboard's Shell tab -- the
customer never sees an `ssh` command; the moment they open the tab, the
frontend calls POST /environments/{id}/shell/ticket/ and opens a
WebSocket straight to this process, which drops them into a real
interactive shell. Uses the *exact* same isolation as the SSH gateway
(environments/sshd.py): a per-environment, non-root, no-sudo Docker
sandbox container via deployment_engine.adapter's shell_target(). Only
the transport differs (WebSocket + PTY instead of an SSH channel + PTY);
run this as its own long-running process, same reasoning as `runsshd` --
it owns per-session subprocesses that don't belong in the WSGI/Celery
process model.

Run with `manage.py runtermd`.
"""

import asyncio
import fcntl
import json
import os
import pty
import struct
import termios
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from asgiref.sync import sync_to_async
from django.conf import settings
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from accounts.models import User
from audit.models import record
from core.ip import client_ip_from_headers
from deployment_engine.adapter import get_engine
from environments.models import Environment
from environments.shell_tickets import resolve_ticket
from environments.views import _can_shell


def _set_pty_size(fd: int, cols: int, rows: int) -> None:
    if not cols or not rows:
        cols, rows = 80, 24
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


async def _resolve_ticket_to_session(ticket: str):
    """Re-validates the ticket (signature, freshness, single-use) *and*
    re-runs the same role check the ticket-issuing endpoint used -- a
    ticket only proves it was legitimately issued a few seconds ago for
    this (user, environment) pair, not that authorization can't have
    changed since, so we check again rather than trusting it blindly."""
    resolved = resolve_ticket(ticket)
    if not resolved:
        return None
    user_id, environment_id = resolved

    try:
        user = await User.objects.aget(pk=user_id)
        environment = await Environment.objects.select_related("project__workspace").aget(pk=environment_id)
    except (User.DoesNotExist, Environment.DoesNotExist, ValueError):
        return None

    authorized = await sync_to_async(_can_shell)(user, environment)
    if not authorized:
        return None
    return user, environment


async def _pump_pty_to_ws(master_fd: int, ws: ServerConnection) -> None:
    loop = asyncio.get_event_loop()
    try:
        while True:
            data = await loop.run_in_executor(None, os.read, master_fd, 4096)
            if not data:
                break
            await ws.send(data)
    except (OSError, ConnectionClosed):
        pass


async def _pump_ws_to_pty(ws: ServerConnection, master_fd: int) -> None:
    """
    Protocol: binary frames are raw keystroke bytes written straight to
    the PTY; text frames are always JSON control messages (currently just
    resize). Keystrokes must never be sent as text -- a JS string like
    "1" or "true" is itself valid JSON, so guessing "is this control or
    data?" from a text frame's content is unreliable. The frame type is
    the only thing that's actually unambiguous.
    """
    try:
        async for message in ws:
            if isinstance(message, bytes):
                os.write(master_fd, message)
                continue
            try:
                control = json.loads(message)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(control, dict):
                continue
            if control.get("type") == "resize":
                _set_pty_size(master_fd, control.get("cols", 80), control.get("rows", 24))
    except (OSError, ConnectionClosed):
        pass


async def handler(ws: ServerConnection) -> None:
    query = parse_qs(urlsplit(ws.request.path).query)
    ticket = (query.get("ticket") or [None])[0]
    if not ticket:
        await ws.close(code=4401, reason="missing ticket")
        return

    resolved = await _resolve_ticket_to_session(ticket)
    if not resolved:
        await ws.close(code=4403, reason="invalid or expired ticket")
        return
    user, environment = resolved
    started_at = datetime.now(timezone.utc)
    peer_ip = ws.remote_address[0] if ws.remote_address else ""
    client_ip = client_ip_from_headers(ws.request.headers, peer_ip)

    try:
        target = await sync_to_async(get_engine().shell_target)(environment)
    except Exception as exc:  # noqa: BLE001 -- surfaced to the customer's terminal, not swallowed
        await ws.send(f"runcify: could not prepare shell sandbox: {exc}\r\n".encode())
        await ws.close(code=1011, reason="sandbox error")
        return

    master_fd, slave_fd = pty.openpty()
    _set_pty_size(slave_fd, 80, 24)

    child = await asyncio.create_subprocess_exec(
        "docker", "exec", "-it", "-u", target.exec_user, target.container_ref, "bash", "-l",
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        start_new_session=True,
    )
    os.close(slave_fd)

    pump_out = asyncio.create_task(_pump_pty_to_ws(master_fd, ws))
    pump_in = asyncio.create_task(_pump_ws_to_pty(ws, master_fd))

    try:
        await asyncio.wait([pump_out, pump_in], return_when=asyncio.FIRST_COMPLETED)
    finally:
        pump_out.cancel()
        pump_in.cancel()
        if child.returncode is None:
            child.kill()
        await child.wait()
        os.close(master_fd)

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
    host = host or settings.TERM_GATEWAY_HOST
    port = port or settings.TERM_GATEWAY_PORT
    async with serve(handler, host, port):
        await asyncio.Event().wait()  # serve forever

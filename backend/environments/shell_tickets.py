"""
Short-lived, single-use tickets that hand off an already-authorized shell
session from the normal JWT-authenticated REST API to the standalone
`manage.py runtermd` WebSocket process (which cannot easily read an
Authorization header from a browser WebSocket handshake).

A ticket only ever encodes (user_id, environment_id) -- the WS server
still re-resolves both objects and re-runs the exact same role check
(_can_shell) the REST endpoint used to issue it, rather than trusting the
ticket's mere existence as proof of authorization forever. The signature
proves the ticket wasn't tampered with; max_age proves it's fresh;
`consume_ticket` proves it hasn't already been used to open a session.
"""

from django.core.cache import cache
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner

_SALT = "runcify-shell-ticket"
_MAX_AGE_SECONDS = 20


def issue_ticket(user_id: str, environment_id: str) -> str:
    signer = TimestampSigner(salt=_SALT)
    return signer.sign(f"{user_id}:{environment_id}")


def resolve_ticket(ticket: str) -> tuple[str, str] | None:
    """Returns (user_id, environment_id) if `ticket` is validly signed,
    unexpired, and not already consumed -- and atomically marks it
    consumed so it can never be used a second time. None otherwise."""
    signer = TimestampSigner(salt=_SALT)
    try:
        value = signer.unsign(ticket, max_age=_MAX_AGE_SECONDS)
    except (BadSignature, SignatureExpired):
        return None

    # cache.add() only succeeds if the key doesn't already exist -- this
    # is the replay guard, not just bookkeeping. Two concurrent redeem
    # attempts with the same ticket: exactly one wins the add().
    if not cache.add(f"shell-ticket-used:{ticket}", True, timeout=_MAX_AGE_SECONDS + 5):
        return None

    user_id, environment_id = value.split(":", 1)
    return user_id, environment_id

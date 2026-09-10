"""
Reusable one-time-code helper backed by the Valkey cache -- used for
passwordless email login (accounts/views.py) and for gating sensitive
actions like restoring a backup onto production (environments/views.py).
One implementation so both flows expire/consume codes the same way.
"""

import secrets

from django.core.cache import cache

OTP_TTL_SECONDS = 10 * 60
OTP_MAX_ATTEMPTS = 5


def _code_key(purpose: str, identifier: str) -> str:
    return f"otp:{purpose}:{identifier}:code"


def _attempts_key(purpose: str, identifier: str) -> str:
    return f"otp:{purpose}:{identifier}:attempts"


def generate_otp(purpose: str, identifier: str) -> str:
    """Creates (or replaces) a 6-digit code for this purpose+identifier pair."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    cache.set(_code_key(purpose, identifier), code, timeout=OTP_TTL_SECONDS)
    cache.delete(_attempts_key(purpose, identifier))
    return code


def verify_otp(purpose: str, identifier: str, code: str) -> bool:
    """
    Consumes the code on success. Locks out further attempts for this
    purpose+identifier once OTP_MAX_ATTEMPTS wrong guesses have been made,
    so a 6-digit code can't be brute-forced within its TTL window.
    """
    if not code:
        return False
    attempts_key = _attempts_key(purpose, identifier)
    attempts = cache.get(attempts_key, 0)
    if attempts >= OTP_MAX_ATTEMPTS:
        return False

    cached = cache.get(_code_key(purpose, identifier))
    if cached and secrets.compare_digest(cached, code):
        cache.delete(_code_key(purpose, identifier))
        cache.delete(attempts_key)
        return True

    cache.set(attempts_key, attempts + 1, timeout=OTP_TTL_SECONDS)
    return False

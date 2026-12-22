"""TOTP two-factor helpers: enrolment, verification, one-time recovery codes."""

import base64
import hashlib
import io
import secrets

import pyotp
import qrcode
from django.core.cache import cache

from accounts.models import TwoFactor

RECOVERY_CODE_COUNT = 8
LOCK_AFTER = 5  # wrong codes in a row...
LOCK_SECONDS = 15 * 60  # ...lock further tries for this long, whatever IP they come from


def has_two_factor(user) -> bool:
    return TwoFactor.objects.filter(user=user).exists()


def new_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(user, secret: str, issuer: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=issuer)


def qr_data_url(uri: str) -> str:
    buf = io.BytesIO()
    qrcode.make(uri).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _hash(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def enable(user, secret: str) -> list[str]:
    """Turns 2FA on and returns the recovery codes. They are shown once and never stored in plain text."""
    codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(RECOVERY_CODE_COUNT)]
    TwoFactor.objects.update_or_create(user=user, defaults={"secret": secret, "recovery_hashes": [_hash(c) for c in codes]})
    return codes


def disable(user) -> None:
    TwoFactor.objects.filter(user=user).delete()


def is_locked(user) -> bool:
    return cache.get(f"2fa-fail:{user.id}", 0) >= LOCK_AFTER


def _failed(user) -> bool:
    key = f"2fa-fail:{user.id}"
    cache.add(key, 0, LOCK_SECONDS)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, LOCK_SECONDS)
    return False


def verify(user, code) -> bool:
    """Accepts a current authenticator code or an unused recovery code (which it consumes).

    Five wrong tries lock the account's 2FA for 15 minutes (per account, not per IP, so a spread-out
    attack does not get five tries per address), and an authenticator code works only once.
    """
    code = str(code or "").strip()
    if not code:
        return False
    tf = TwoFactor.objects.filter(user=user).first()
    if not tf:
        return True
    if is_locked(user):
        return False
    if code.isdigit() and len(code) == 6:
        if not pyotp.TOTP(tf.secret).verify(code, valid_window=1):
            return _failed(user)
        if not cache.add(f"2fa-used:{user.id}:{code}", 1, 120):  # replay of a code just used
            return _failed(user)
        cache.delete(f"2fa-fail:{user.id}")
        return True
    digest = _hash(code)
    if digest in tf.recovery_hashes:
        tf.recovery_hashes = [h for h in tf.recovery_hashes if h != digest]
        tf.save(update_fields=["recovery_hashes"])
        cache.delete(f"2fa-fail:{user.id}")
        return True
    return _failed(user)

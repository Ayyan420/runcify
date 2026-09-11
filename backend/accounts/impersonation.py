"""
One-time exchange code for the Django Admin's "Login as this user" action
(accounts/admin.py's UserAdmin.impersonate_link + ImpersonateStartView).

The customer-facing frontend authenticates entirely with JWTs (see
accounts/views.py's LoginView/RefreshToken usage) -- there is no Django
session cookie it ever reads. A staff member is authenticated via a
Django session in the Ops Panel, so simply calling django.contrib.auth's
login() for the target user (the way session-based "impersonate" packages
work) would authenticate the *admin's own browser tab* into a Django
session the frontend never looks at -- it would not put the customer's
dashboard in front of the operator at all.

Instead: minting real JWTs for the target user server-side and handing
them to the browser directly would put a live access/refresh token pair
into the URL, which can leak via browser history, referrer headers, or
server access logs. So this hands over a short-lived, single-use opaque
code instead (reusing the same cache backend core/otp.py already uses),
and a dedicated public endpoint (accounts/views.py's
ImpersonationExchangeView) trades that code for real JWTs exactly once,
within a narrow TTL.
"""

import secrets

from django.core.cache import cache

IMPERSONATION_TTL_SECONDS = 60


def _key(code: str) -> str:
    return f"impersonate:{code}"


def create_impersonation_code(user_id) -> str:
    code = secrets.token_urlsafe(32)
    cache.set(_key(code), str(user_id), timeout=IMPERSONATION_TTL_SECONDS)
    return code


def consume_impersonation_code(code: str) -> str | None:
    """Returns the target user id and deletes the code (single use), or None if invalid/expired."""
    key = _key(code)
    user_id = cache.get(key)
    if user_id:
        cache.delete(key)
    return user_id

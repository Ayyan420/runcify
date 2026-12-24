import uuid

import requests
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth.password_validation import validate_password
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts import avatars, emailverify
from accounts.impersonation import consume_impersonation_code
from accounts import devices, twofactor
from accounts.models import SSHPublicKey, User
from accounts.serializers import ChangePasswordSerializer, SSHPublicKeySerializer, SignupSerializer
from audit.models import record
from branding.email_delivery import send_platform_email
from branding.models import BrandConfig
from core.ip import client_ip_from_headers
from core.otp import generate_otp, verify_otp
from workspaces.models import Workspace

EMAIL_OTP_PURPOSE = "email_login"


def _two_factor_block(user, request):
    """
    None when the sign-in may continue; otherwise the 401 to return. A
    customer with 2FA on must send `totp_code` (an authenticator code or an
    unused recovery code) together with their first factor.
    """
    if not user or not twofactor.has_two_factor(user):
        return None
    code = request.data.get("totp_code")
    if not code:
        return Response({"error": {"code": "two_factor_required", "message": "Enter the code from your authenticator app."}}, status=401)
    if twofactor.is_locked(user):
        return Response({"error": {"code": "two_factor_locked", "message": "Too many wrong codes. Try again in 15 minutes."}}, status=429)
    if not twofactor.verify(user, code):
        return Response({"error": {"code": "invalid_two_factor", "message": "That code is not valid."}}, status=401)
    return None


def _sso_finish(request, user, created: bool, provider: str):
    """
    Shared tail of every "sign in with X" flow. The provider proved the email, but a
    customer who turned on two-factor still needs their authenticator: instead of
    tokens they get a short-lived pending token to exchange, with the code, at
    /auth/sso/2fa/. Nothing is issued until that succeeds.
    """
    ip = client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", ""))
    if twofactor.has_two_factor(user):
        pending = uuid.uuid4().hex
        cache.set(f"sso-pending:{pending}", {"user": str(user.id), "provider": provider, "tries": 0}, timeout=300)
        return Response({"error": {"code": "two_factor_required", "message": "Enter the code from your authenticator app."}, "pending_token": pending}, status=401)
    record(f"user.{provider}_{'signup' if created else 'login'}", user, actor=user, ip=ip)
    devices.check(user, request)
    refresh = RefreshToken.for_user(user)
    return Response({"access": str(refresh.access_token), "refresh": str(refresh)})


def _proved(user) -> None:
    """The person has just shown that the address is theirs. If nobody had before, a password on the account may be a stranger's who registered this address
    first: it stops working, and so does every session made with it (CHECK_REVOKE_TOKEN). The owner can set a new one with "Forgot password".
    With two-factor on, nothing changes: the code is still asked for, so a mailbox alone opens nothing."""
    if not user.email_verified_at and not twofactor.has_two_factor(user):
        user.email_verified_at = timezone.now()
        user.set_unusable_password()
        user.save(update_fields=["email_verified_at", "password"])
        SSHPublicKey.objects.filter(user=user).delete()


def _sso_user(email: str):
    user, created = User.objects.get_or_create(email=email.lower(), defaults={"email_verified_at": timezone.now()})
    _proved(user)
    if created:
        Workspace.objects.create(name=f"{user.email}'s workspace", owner=user)
    return user, created


class LoginView(TokenObtainPairView):
    throttle_scope = "auth"

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:
            email = (request.data.get("email") or "").strip().lower()
            user = User.objects.filter(email__iexact=email).first()
            blocked = _two_factor_block(user, request)
            if blocked is not None:
                return blocked
            if user:
                record("user.login", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
                devices.check(user, request)
        return response


class SignupView(APIView):
    """
    docs/dev/04-api-reference.md: POST /auth/signup/ -- creates User +
    Workspace, sends verification email. docs/dev/03-data-model.md: "A
    signup creates exactly one User and one Workspace for MVP."
    """

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        Workspace.objects.create(name=f"{user.email}'s workspace", owner=user)

        emailverify.send_link(user)

        return Response(
            {"id": str(user.id), "email": user.email}, status=status.HTTP_201_CREATED
        )


class VerifyEmailView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        token = request.data.get("token")
        user_id = cache.get(f"email-verify:{token}")
        if not user_id:
            return Response({"error": {"code": "invalid_token", "message": "Invalid or expired token"}}, status=400)

        from django.utils import timezone

        User.objects.filter(id=user_id).update(email_verified_at=timezone.now())
        cache.delete(f"email-verify:{token}")
        return Response({"verified": True})


class ResendVerificationView(APIView):
    """POST /auth/verify-email/resend/ -- a new link for the signed-in person."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "otp_request"

    def post(self, request):
        if request.user.email_verified:
            return Response({"verified": True})
        if not emailverify.send_link(request.user):
            return Response({"error": {"code": "email_failed", "message": "The e-mail could not be sent. Try again later or contact support."}}, status=503)
        return Response({"sent": True})


class ForgotPasswordView(APIView):
    """
    POST /auth/forgot-password/ -- same cache-token pattern SignupView uses
    for email verification. Always returns 200 regardless of whether the
    email exists, so this endpoint can't be used to enumerate accounts.
    """

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        user = User.objects.filter(email__iexact=email).first()
        if user:
            token = uuid.uuid4().hex
            cache.set(f"password-reset:{token}", str(user.id), timeout=60 * 30)
            brand = BrandConfig.objects.first()
            product_name = brand.product_name if brand else "Runcify"
            reset_url = f"{settings.FRONTEND_URL}/reset-password?token={token}"
            send_platform_email(
                user.email,
                f"Reset your {product_name} password",
                f"Reset your password here:\n{reset_url}\n\nThis link expires in 30 minutes.",
            )
        return Response({"sent": True})


class ResetPasswordView(APIView):
    """POST /auth/reset-password/ -- consumes a forgot-password token."""

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        token = request.data.get("token")
        new_password = request.data.get("new_password") or ""
        user_id = cache.get(f"password-reset:{token}")
        if not user_id:
            return Response({"error": {"code": "invalid_token", "message": "Invalid or expired reset link."}}, status=400)

        user = get_object_or_404(User, id=user_id)
        try:
            validate_password(new_password, user=user)
        except DjangoValidationError as exc:
            return Response({"error": {"code": "invalid_password", "message": " ".join(exc.messages)}}, status=400)

        _proved(user)  # the link was in their mailbox
        user.set_password(new_password)
        user.save(update_fields=["password"])
        cache.delete(f"password-reset:{token}")
        record("user.password_reset", user, actor=user)
        return Response({"reset": True})


class MeView(APIView):
    """
    GET /auth/me/ -- the frontend's app shell needs to render the logged-in
    user's identity (sidebar user chip) without decoding the JWT client-side.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(self._payload(request.user))

    def patch(self, request):
        """Change first and last name (the only profile fields). Letters, spaces and common name marks; up to 60 characters."""
        import re

        user = request.user
        for field in ("first_name", "last_name"):
            if field in request.data:
                value = str(request.data[field] or "").strip()
                if len(value) > 60 or re.search(r"[<>{}\\/@]", value):
                    return Response({"error": {"code": "invalid_name", "message": "Names are up to 60 characters, without symbols like < > { } / @."}}, status=400)
                setattr(user, field, value)
        user.save(update_fields=["first_name", "last_name"])
        return Response(self._payload(user))

    @staticmethod
    def _payload(user):
        workspace = user.owned_workspaces.first()
        return (
            {
                "id": str(user.id),
                "email": user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "avatar": avatars.data_url(user),
                "email_verified": user.email_verified,
                "must_confirm_email": emailverify.must_confirm(user),
                "workspace_name": workspace.name if workspace else None,
                "is_staff": user.is_staff,
            }
        )


class AvatarView(APIView):
    """POST a picture (multipart field `file`), DELETE to go back to the initials."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        upload = request.FILES.get("file")
        try:
            if not upload:
                raise avatars.BadPicture("Choose a picture.")
            if upload.size > avatars.MAX_BYTES:
                raise avatars.BadPicture("The picture is larger than 8 MB.")
            request.user.avatar = avatars.make(upload.read())
        except avatars.BadPicture as exc:
            return Response({"error": {"code": "bad_picture", "message": str(exc)}}, status=400)
        request.user.save(update_fields=["avatar"])
        return Response({"avatar": avatars.data_url(request.user)})

    def delete(self, request):
        request.user.avatar = None
        request.user.save(update_fields=["avatar"])
        return Response({"avatar": ""})


class ChangePasswordView(APIView):
    """POST /auth/change-password/ -- docs/README.md's account settings ask."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        record("user.password_changed", request.user, actor=request.user)
        # Every other session ends now (CHECK_REVOKE_TOKEN); this one goes on with new tokens.
        refresh = RefreshToken.for_user(request.user)
        return Response({"changed": True, "access": str(refresh.access_token), "refresh": str(refresh)})


class GoogleLoginView(APIView):
    """
    POST /auth/google/ with a Google ID token. Creates the customer user
    and workspace on first login, then returns the same JWT shape as
    email/password login.
    """

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        credential = request.data.get("credential") or request.data.get("id_token")
        if not credential:
            return Response({"error": {"code": "missing_credential", "message": "Google credential is required."}}, status=400)
        client_id = settings.GOOGLE_OAUTH_CLIENT_ID
        if not client_id:
            return Response({"error": {"code": "google_not_configured", "message": "GOOGLE_OAUTH_CLIENT_ID is not set."}}, status=503)

        try:
            res = requests.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": credential}, timeout=15)
            data = res.json()
        except requests.RequestException as exc:
            return Response({"error": {"code": "google_api_error", "message": str(exc)}}, status=503)

        if res.status_code >= 400 or data.get("aud") != client_id or not data.get("email") or str(data.get("email_verified")).lower() != "true":
            return Response({"error": {"code": "invalid_google_token", "message": "Google token could not be verified."}}, status=400)

        user, created = _sso_user(data["email"])
        return _sso_finish(request, user, created, "google")


class EmailOTPRequestView(APIView):
    """
    POST /auth/email-otp/request/ with {email} -- sends a 6-digit login
    code, the passwordless alternative to email/password. Always responds
    {sent: true} regardless of whether the email exists (same
    account-enumeration protection as ForgotPasswordView); the code itself
    only reaches the inbox that's actually theirs.
    """

    permission_classes = [AllowAny]
    throttle_scope = "otp_request"

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        if not email:
            return Response({"error": {"code": "email_required", "message": "Email is required."}}, status=400)

        code = generate_otp(EMAIL_OTP_PURPOSE, email)
        brand = BrandConfig.objects.first()
        product_name = brand.product_name if brand else "Runcify"
        try:
            send_platform_email(
                email,
                f"Your {product_name} login code",
                f"Your login code is {code}. It expires in 10 minutes.\n\n"
                f"If you didn't request this, you can ignore this email.",
            )
        except Exception:
            return Response(
                {"error": {"code": "email_delivery_failed", "message": "Could not send the login code. Try again shortly."}},
                status=503,
            )
        return Response({"sent": True})


class EmailOTPVerifyView(APIView):
    """
    POST /auth/email-otp/verify/ with {email, code} -- verifies the code
    from EmailOTPRequestView and issues JWTs. Creates the user + Workspace
    on first login, same as GoogleLoginView, so email-code login can also
    double as passwordless signup.
    """

    permission_classes = [AllowAny]
    throttle_scope = "otp_verify"

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        code = (request.data.get("code") or "").strip()
        if not email or not code:
            return Response({"error": {"code": "missing_fields", "message": "Email and code are required."}}, status=400)

        existing = User.objects.filter(email__iexact=email).first()
        # Checked before the emailed code is consumed, so asking for the
        # authenticator code does not burn the one-time email code.
        if existing and twofactor.has_two_factor(existing) and not request.data.get("totp_code"):
            return _two_factor_block(existing, request)

        if not verify_otp(EMAIL_OTP_PURPOSE, email, code):
            return Response({"error": {"code": "invalid_code", "message": "That code is invalid or has expired."}}, status=400)

        if existing:
            _proved(existing)
        blocked = _two_factor_block(existing, request)
        if blocked is not None:
            return blocked

        user, created = User.objects.get_or_create(email=email, defaults={"email_verified_at": timezone.now()})
        if created:
            Workspace.objects.create(name=f"{user.email}'s workspace", owner=user)
            record("user.email_otp_signup", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
        else:
            record("user.email_otp_login", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
            devices.check(user, request)

        refresh = RefreshToken.for_user(user)
        return Response({"access": str(refresh.access_token), "refresh": str(refresh)})


class ImpersonationExchangeView(APIView):
    """
    POST /auth/impersonate/exchange/ with {code} -- the second half of the
    Ops Panel's "Login as this user" action (accounts/admin.py's
    ImpersonateStartView mints the code and redirects the operator's
    browser here via the frontend's /impersonate/:code route). Public
    (AllowAny) by necessity -- the browser making this call is not
    authenticated as anyone yet -- but the code itself is single-use,
    60-second-lived, and only ever handed out to an already-verified
    superuser by ImpersonateStartView, so possessing a valid code IS the
    authorization.
    """

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        code = (request.data.get("code") or "").strip()
        if not code:
            return Response({"error": {"code": "code_required", "message": "Code is required."}}, status=400)

        user_id = consume_impersonation_code(code)
        if not user_id:
            return Response(
                {"error": {"code": "invalid_code", "message": "This impersonation link has expired or was already used."}},
                status=400,
            )

        try:
            user = User.objects.get(pk=user_id, is_active=True)
        except (User.DoesNotExist, ValueError, DjangoValidationError):
            return Response({"error": {"code": "invalid_code", "message": "This impersonation link is no longer valid."}}, status=400)

        record("user.impersonation_exchanged", user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
        refresh = RefreshToken.for_user(user)
        refresh["by_staff"] = True  # carried into every access token made from it (accounts/staff_session.py)
        return Response({"access": str(refresh.access_token), "refresh": str(refresh)})


class SSHKeyListCreateView(generics.ListCreateAPIView):
    """
    /api/account/ssh-keys/ -- docs/dev/19-restricted-shell.md. Registering
    a key here is what lets environments/sshd.py's gateway recognize this
    user when they `ssh env-<id>@...`.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = SSHPublicKeySerializer

    def get_queryset(self):
        return SSHPublicKey.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        key = serializer.save()
        record("user.ssh_key_added", key, actor=self.request.user, label=key.label, fingerprint=key.fingerprint)


class SSHKeyDeleteView(generics.DestroyAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = SSHPublicKeySerializer

    def get_object(self):
        return get_object_or_404(SSHPublicKey, pk=self.kwargs["pk"], user=self.request.user)

    def perform_destroy(self, instance):
        record("user.ssh_key_removed", instance, actor=self.request.user, label=instance.label, fingerprint=instance.fingerprint)
        instance.delete()


class TwoFactorStatusView(APIView):
    """GET /auth/2fa/ -- is two-factor sign-in on, and how many recovery codes are left."""

    def get(self, request):
        tf = getattr(request.user, "two_factor", None) if twofactor.has_two_factor(request.user) else None
        return Response({"enabled": bool(tf), "recovery_codes_left": len(tf.recovery_hashes) if tf else 0})


class TwoFactorSetupView(APIView):
    """POST /auth/2fa/setup/ -- starts enrolment; nothing is on until /confirm/ proves the app works."""

    throttle_scope = "auth"

    def post(self, request):
        if twofactor.has_two_factor(request.user):
            return Response({"error": {"code": "already_enabled", "message": "Two-factor sign-in is already on. Turn it off first to enrol again."}}, status=409)
        secret = twofactor.new_secret()
        cache.set(f"2fa-setup:{request.user.id}", secret, timeout=600)
        brand = BrandConfig.objects.first()
        uri = twofactor.provisioning_uri(request.user, secret, brand.product_name if brand else "Runcify")
        return Response({"secret": secret, "uri": uri, "qr_code": twofactor.qr_data_url(uri)})


class TwoFactorConfirmView(APIView):
    """POST /auth/2fa/confirm/ {code} -- turns 2FA on and returns the recovery codes, once."""

    throttle_scope = "auth"

    def post(self, request):
        secret = cache.get(f"2fa-setup:{request.user.id}")
        if not secret:
            return Response({"error": {"code": "setup_expired", "message": "Setup expired. Start again."}}, status=400)
        import pyotp

        if not pyotp.TOTP(secret).verify(str(request.data.get("code", "")).strip(), valid_window=1):
            return Response({"error": {"code": "invalid_two_factor", "message": "That code is not valid. Check your phone's clock and try again."}}, status=400)
        codes = twofactor.enable(request.user, secret)
        cache.delete(f"2fa-setup:{request.user.id}")
        record("user.2fa_enabled", request.user, actor=request.user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
        return Response({"enabled": True, "recovery_codes": codes})


class TwoFactorDisableView(APIView):
    """POST /auth/2fa/disable/ {password, code} -- needs the password and a current code."""

    throttle_scope = "auth"

    def post(self, request):
        if not request.user.check_password(str(request.data.get("password", ""))):
            return Response({"error": {"code": "wrong_password", "message": "Wrong password."}}, status=403)
        if not twofactor.verify(request.user, request.data.get("code")):
            return Response({"error": {"code": "invalid_two_factor", "message": "That code is not valid."}}, status=403)
        twofactor.disable(request.user)
        record("user.2fa_disabled", request.user, actor=request.user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
        return Response({"enabled": False})


class SSOTwoFactorView(APIView):
    """POST /auth/sso/2fa/ {pending_token, totp_code} -- second step of Google/GitHub sign-in for accounts with 2FA."""

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        key = f"sso-pending:{request.data.get('pending_token', '')}"
        pending = cache.get(key)
        if not pending:
            return Response({"error": {"code": "expired", "message": "That sign-in expired. Start again."}}, status=400)
        user = generics.get_object_or_404(User, id=pending["user"])
        if not twofactor.verify(user, request.data.get("totp_code")):
            pending["tries"] += 1
            if pending["tries"] >= 5:
                cache.delete(key)
            else:
                cache.set(key, pending, timeout=300)
            return Response({"error": {"code": "invalid_two_factor", "message": "That code is not valid."}}, status=401)
        cache.delete(key)
        record(f"user.{pending['provider']}_login", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
        devices.check(user, request)
        refresh = RefreshToken.for_user(user)
        return Response({"access": str(refresh.access_token), "refresh": str(refresh)})


class GitHubLoginUrlView(APIView):
    """GET /auth/github/url/ -- where to send the browser. The state value is single use."""

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def get(self, request):
        import secrets
        from urllib.parse import urlencode

        if not (settings.GITHUB_APP_CLIENT_ID and settings.GITHUB_APP_CLIENT_SECRET):
            return Response({"error": {"code": "github_not_configured", "message": "GitHub sign-in is not set up."}}, status=503)
        state = secrets.token_urlsafe(24)
        cache.set(f"gh-login-state:{state}", 1, timeout=600)
        params = urlencode({
            "client_id": settings.GITHUB_APP_CLIENT_ID, "scope": "read:user user:email", "state": state,
            "redirect_uri": f"{settings.FRONTEND_URL}/auth/github/callback",
        })
        return Response({"url": f"https://github.com/login/oauth/authorize?{params}"})


class GitHubLoginView(APIView):
    """
    POST /auth/github/ {code, state}. Only a primary, verified GitHub email is
    trusted, because the account is matched to a Runcify user by that email.
    """

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def post(self, request):
        from github_integration.client import GitHubIntegrationError, exchange_oauth_code

        state = str(request.data.get("state", ""))
        if not state or not cache.get(f"gh-login-state:{state}"):
            return Response({"error": {"code": "bad_state", "message": "This sign-in link expired or was already used. Start again."}}, status=400)
        cache.delete(f"gh-login-state:{state}")
        try:
            token = exchange_oauth_code(str(request.data.get("code", "")))
            res = requests.get(
                "https://api.github.com/user/emails",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, timeout=15,
            )
            emails = res.json() if res.status_code == 200 else []
        except (GitHubIntegrationError, requests.RequestException) as exc:
            return Response({"error": {"code": "github_api_error", "message": str(exc)[:200]}}, status=503)
        primary = next((e["email"] for e in emails if isinstance(e, dict) and e.get("primary") and e.get("verified")), None)
        if not primary:
            return Response({"error": {"code": "no_verified_email", "message": "Your GitHub account has no verified primary email we can read."}}, status=400)
        user, created = _sso_user(primary)
        return _sso_finish(request, user, created, "github")

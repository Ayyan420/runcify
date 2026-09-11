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

from accounts.impersonation import consume_impersonation_code
from accounts.models import SSHPublicKey, User
from accounts.serializers import ChangePasswordSerializer, SSHPublicKeySerializer, SignupSerializer
from audit.models import record
from branding.email_delivery import send_platform_email
from branding.models import BrandConfig
from core.ip import client_ip_from_headers
from core.otp import generate_otp, verify_otp
from workspaces.models import Workspace

EMAIL_OTP_PURPOSE = "email_login"


class LoginView(TokenObtainPairView):
    throttle_scope = "auth"

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:
            email = (request.data.get("email") or "").strip().lower()
            user = User.objects.filter(email__iexact=email).first()
            if user:
                record("user.login", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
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

        token = uuid.uuid4().hex
        cache.set(f"email-verify:{token}", str(user.id), timeout=60 * 60 * 24)
        brand = BrandConfig.objects.first()
        product_name = brand.product_name if brand else "Runcify"
        verify_url = f"{settings.FRONTEND_URL}/login?verify={token}"
        send_platform_email(
            user.email,
            f"Verify your {product_name} account",
            f"Welcome to {product_name}.\n\nVerify your email address:\n{verify_url}\n\nThis link expires in 24 hours.",
        )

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
        user = request.user
        workspace = user.owned_workspaces.first()
        return Response(
            {
                "id": str(user.id),
                "email": user.email,
                "email_verified": user.email_verified,
                "workspace_name": workspace.name if workspace else None,
            }
        )


class ChangePasswordView(APIView):
    """POST /auth/change-password/ -- docs/README.md's account settings ask."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        record("user.password_changed", request.user, actor=request.user)
        return Response({"changed": True})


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

        if res.status_code >= 400 or data.get("aud") != client_id or not data.get("email"):
            return Response({"error": {"code": "invalid_google_token", "message": "Google token could not be verified."}}, status=400)

        email = data["email"].lower()
        user, created = User.objects.get_or_create(
            email=email,
            defaults={"email_verified_at": timezone.now()},
        )
        if not user.email_verified_at:
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified_at"])
        if created:
            Workspace.objects.create(name=f"{user.email}'s workspace", owner=user)
            record("user.google_signup", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
        else:
            record("user.google_login", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))

        refresh = RefreshToken.for_user(user)
        return Response({"access": str(refresh.access_token), "refresh": str(refresh)})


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

        if not verify_otp(EMAIL_OTP_PURPOSE, email, code):
            return Response({"error": {"code": "invalid_code", "message": "That code is invalid or has expired."}}, status=400)

        user, created = User.objects.get_or_create(email=email, defaults={"email_verified_at": timezone.now()})
        if not user.email_verified_at:
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified_at"])
        if created:
            Workspace.objects.create(name=f"{user.email}'s workspace", owner=user)
            record("user.email_otp_signup", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))
        else:
            record("user.email_otp_login", user, actor=user, ip=client_ip_from_headers(request.headers, request.META.get("REMOTE_ADDR", "")))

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

"""
Staff/Django Admin MFA -- Runcify's entire control plane sits behind
django.contrib.admin, which used to be reachable with just a staff
account's password. One leaked staff credential meant real access to
every customer's infrastructure (Server SSH details, Stripe customer
records, backup contents). This adds a second factor -- an emailed
6-digit code, reusing core/otp.py's helper (the same one already gating
production-restore) rather than a new TOTP dependency -- required once
per session before a staff user can use anything under /admin/.
"""

from django import forms
from django.shortcuts import redirect, render
from django.urls import reverse
from unfold.widgets import UnfoldAdminTextInputWidget

from branding.email_delivery import send_platform_email
from branding.models import BrandConfig
from core.otp import generate_otp, verify_otp

STAFF_MFA_PURPOSE = "staff_admin_mfa"
SESSION_VERIFIED_KEY = "mfa_verified"
SESSION_CODE_SENT_KEY = "mfa_code_sent"

# Paths under /admin/ that must stay reachable without a verified session,
# or logging in / out / viewing the code form would infinite-redirect.
_EXEMPT_ADMIN_PATHS = {"/admin/login/", "/admin/logout/", "/admin/mfa/"}


class StaffMFACodeForm(forms.Form):
    code = forms.CharField(
        max_length=6, min_length=6, label="Verification code",
        widget=UnfoldAdminTextInputWidget(attrs={"autofocus": True, "autocomplete": "one-time-code", "inputmode": "numeric"}),
    )


def _send_code(user):
    code = generate_otp(STAFF_MFA_PURPOSE, str(user.id))
    brand = BrandConfig.objects.first()
    product_name = brand.product_name if brand else "Runcify"
    send_platform_email(
        user.email,
        f"Your {product_name} Ops Panel verification code",
        f"Your verification code is {code}. It expires in 10 minutes.\n\n"
        "If you didn't just try to log in to the Ops Panel, change your password immediately.",
    )


class StaffMFAMiddleware:
    """
    Gates every /admin/ request behind a verified emailed code, once per
    Django session. A staff user who has just password-authenticated gets
    a code sent automatically on their first gated request, then is
    redirected to /admin/mfa/ until they enter it.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/admin/") and request.path not in _EXEMPT_ADMIN_PATHS:
            user = getattr(request, "user", None)
            if user is not None and user.is_authenticated and user.is_staff:
                if not request.session.get(SESSION_VERIFIED_KEY):
                    if not request.session.get(SESSION_CODE_SENT_KEY):
                        _send_code(user)
                        request.session[SESSION_CODE_SENT_KEY] = True
                    next_url = request.get_full_path()
                    return redirect(f"{reverse('staff_mfa')}?next={next_url}")
        return self.get_response(request)


def login_as_verified_staff(client, user):
    """
    Test helper: force_login() a staff/superuser AND mark this session's
    MFA as already verified, for tests exercising some other admin
    behavior (e.g. impersonation, broadcast) that isn't itself testing
    StaffMFAMiddleware's own gate -- see StaffMFATests below for that.
    """
    client.force_login(user)
    session = client.session
    session[SESSION_VERIFIED_KEY] = True
    session.save()


def staff_mfa_view(request):
    """
    GET/POST /admin/mfa/ -- the code-entry step StaffMFAMiddleware routes
    an unverified staff session to. ?resend=1 sends a fresh code without
    submitting the form (the previous one may have expired or not arrived).
    """
    user = request.user
    if not user.is_authenticated or not user.is_staff:
        return redirect("admin:login")

    next_url = request.GET.get("next") or reverse("admin:index")

    if request.method == "POST" and "resend" in request.POST:
        _send_code(user)
        return render(request, "admin/staff_mfa.html", {"form": StaffMFACodeForm(), "next": next_url, "resent": True})

    if request.method == "POST":
        form = StaffMFACodeForm(request.POST)
        if form.is_valid() and verify_otp(STAFF_MFA_PURPOSE, str(user.id), form.cleaned_data["code"]):
            request.session[SESSION_VERIFIED_KEY] = True
            request.session.pop(SESSION_CODE_SENT_KEY, None)
            return redirect(next_url)
        form.add_error("code", "That code is invalid or has expired.")
    else:
        form = StaffMFACodeForm()
        if not request.session.get(SESSION_CODE_SENT_KEY):
            _send_code(user)
            request.session[SESSION_CODE_SENT_KEY] = True

    return render(request, "admin/staff_mfa.html", {"form": form, "next": next_url})

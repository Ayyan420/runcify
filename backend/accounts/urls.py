from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from accounts.views import (
    ChangePasswordView,
    EmailOTPRequestView,
    EmailOTPVerifyView,
    ForgotPasswordView,
    GoogleLoginView,
    ImpersonationExchangeView,
    LoginView,
    MeView,
    ResetPasswordView,
    SSHKeyDeleteView,
    SSHKeyListCreateView,
    SignupView,
    VerifyEmailView,
)

urlpatterns = [
    path("signup/", SignupView.as_view(), name="signup"),
    path("verify-email/", VerifyEmailView.as_view(), name="verify-email"),
    path("login/", LoginView.as_view(), name="login"),
    path("forgot-password/", ForgotPasswordView.as_view(), name="forgot-password"),
    path("reset-password/", ResetPasswordView.as_view(), name="reset-password"),
    path("google/", GoogleLoginView.as_view(), name="google-login"),
    path("email-otp/request/", EmailOTPRequestView.as_view(), name="email-otp-request"),
    path("email-otp/verify/", EmailOTPVerifyView.as_view(), name="email-otp-verify"),
    path("impersonate/exchange/", ImpersonationExchangeView.as_view(), name="impersonate-exchange"),
    path("refresh/", TokenRefreshView.as_view(), name="refresh"),
    path("me/", MeView.as_view(), name="me"),
    path("change-password/", ChangePasswordView.as_view(), name="change-password"),
    path("ssh-keys/", SSHKeyListCreateView.as_view(), name="ssh-key-list"),
    path("ssh-keys/<uuid:pk>/", SSHKeyDeleteView.as_view(), name="ssh-key-delete"),
]

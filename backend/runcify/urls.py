from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import include, path
from django.conf import settings

from accounts.mfa import staff_mfa_view
from billing.webhooks import PaymentWebhookView
from github_integration.webhooks import GitHubWebhookView

def root_view(request):
    if request.user.is_authenticated and request.user.is_staff:
        return redirect("/admin/")
    return redirect(settings.FRONTEND_URL)


urlpatterns = [
    path("", root_view, name="site-root"),
    # Must be listed before admin.site.urls -- StaffMFAMiddleware redirects
    # every other /admin/ path here until this session verifies its emailed code.
    path("admin/mfa/", staff_mfa_view, name="staff_mfa"),
    path("admin/", admin.site.urls),  # docs/dev/01-architecture-overview.md: MVP Ops Panel
    path("api/healthz/", lambda request: JsonResponse({"status": "ok"})),
    path("api/auth/", include("accounts.urls")),
    path("api/github/", include("github_integration.urls")),
    path("api/branding/", include("branding.urls")),
    path("api/billing/", include("billing.urls")),
    path("api/infrastructure/", include("infrastructure.urls")),
    path("api/projects/", include("projects.urls")),
    path("api/environments/", include("environments.urls")),
    path("api/notifications/", include("notifications.urls")),
    path("api/webhooks/github/", GitHubWebhookView.as_view(), name="webhook-github"),
    # docs/dev/14-payment-providers.md: one generic endpoint, provider
    # dispatched by slug -- /api/webhooks/stripe/, later /api/webhooks/<other>/.
    path("api/webhooks/<str:provider>/", PaymentWebhookView.as_view(), name="webhook-payment"),
]

if settings.DEBUG:
    # Uploaded branding assets (logo/favicon/OG image/team photos) --
    # served by the reverse proxy in production, by Django itself in dev.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

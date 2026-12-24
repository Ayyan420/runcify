from django.contrib import admin
from django.http import JsonResponse
from django.shortcuts import redirect
from django.views.static import serve
from django.urls import include, path, re_path
from django.conf import settings

from accounts.mfa import staff_mfa_view
from core import operator_more, operator_views, setup_guide
from core.seo import bing_check, google_check, llms_txt, page_head, robots_txt, sitemap_xml
from billing.webhooks import PaymentWebhookView
from github_integration.webhooks import GitHubWebhookView

def root_view(request):
    if request.user.is_authenticated and request.user.is_staff:
        return redirect("/admin/")
    return redirect(settings.FRONTEND_URL)


from core import admin_defaults  # noqa: E402

admin_defaults.apply()  # every admin page searchable and filterable (core/admin_defaults.py)


def favicon_view(request):
    """Browsers ask for /favicon.ico on the admin and API pages: send them to the brand favicon, or answer quietly with no content."""
    from django.http import HttpResponse

    from branding.models import BrandConfig

    brand = BrandConfig.objects.first()
    url = (brand.favicon.url if brand and brand.favicon else "") or (brand.favicon_url if brand else "")
    return redirect(url) if url else HttpResponse(status=204)


urlpatterns = [
    path("favicon.ico", favicon_view),
    re_path(r"^(?P<name>google[0-9a-f]{8,32}\.html)$", google_check),
    path("BingSiteAuth.xml", bing_check),
    path("", root_view, name="site-root"),
    # Must be listed before admin.site.urls -- StaffMFAMiddleware redirects
    # every other /admin/ path here until this session verifies its emailed code.
    path("robots.txt", robots_txt),
    path("sitemap.xml", sitemap_xml),
    path("llms.txt", llms_txt),
    path("admin/mfa/", staff_mfa_view, name="staff_mfa"),
    path("admin/setup/find/", setup_guide.find_view, name="find_setting"),
    path("admin/", admin.site.urls),  # docs/dev/01-architecture-overview.md: MVP Ops Panel
    path("api/page-head/", page_head),
    path("api/healthz/", lambda request: JsonResponse({"status": "ok"})),
    path("api/operator/overview/", operator_views.OverviewView.as_view()),
    path("api/operator/users/", operator_views.UsersView.as_view()),
    path("api/operator/projects/", operator_views.ProjectsView.as_view()),
    path("api/operator/billing/", operator_views.BillingView.as_view()),
    path("api/operator/servers/", operator_views.ServersView.as_view()),
    path("api/operator/audit/", operator_views.AuditView.as_view()),
    path("api/operator/projects/<uuid:project_id>/", operator_views.ProjectDetailView.as_view()),
    path("api/operator/projects/<uuid:project_id>/env/<uuid:env_id>/size/", operator_more.EnvironmentSizeView.as_view()),
    path("api/operator/projects/<uuid:project_id>/env/<uuid:env_id>/<str:action>/", operator_views.ProjectEnvActionView.as_view()),
    path("api/operator/projects/<uuid:project_id>/delete/request/", operator_more.ProjectDeleteRequestView.as_view()),
    path("api/operator/projects/<uuid:project_id>/delete/", operator_more.ProjectDeleteView.as_view()),
    path("api/operator/projects/<uuid:project_id>/trial/", operator_views.ProjectTrialView.as_view()),
    path("api/operator/projects/<uuid:project_id>/impersonate/", operator_views.ProjectImpersonateView.as_view()),
    path("api/operator/users/<uuid:user_id>/", operator_views.UserDetailView.as_view()),
    path("api/operator/users/<uuid:user_id>/impersonate/", operator_views.UserImpersonateView.as_view()),
    path("api/operator/users/<uuid:user_id>/delete/", operator_views.UserDeleteView.as_view()),
    path("api/operator/users/<uuid:user_id>/active/", operator_views.UserActiveView.as_view()),
    path("api/operator/payments/", operator_views.PaymentsView.as_view()),
    path("api/operator/payments/<uuid:payment_id>/<str:action>/", operator_views.PaymentActionView.as_view()),
    path("api/operator/notify/", operator_more.NotifyView.as_view()),
    path("api/operator/backup-requests/", operator_more.BackupRequestsView.as_view()),
    path("api/operator/backup-requests/<uuid:request_id>/reply/", operator_more.BackupRequestReplyView.as_view()),
    path("api/operator/invoices/", operator_more.InvoicesView.as_view()),
    path("api/operator/invoices/export/", operator_more.InvoicesCsvView.as_view()),
    path("api/operator/infrastructure/", operator_more.InfrastructureView.as_view()),
    path("api/operator/servers/<uuid:server_id>/power/", operator_more.ServerPowerView.as_view()),
    path("api/operator/servers/<uuid:server_id>/region/", operator_more.ServerRegionView.as_view()),
    path("api/operator/servers/<uuid:server_id>/<str:action>/", operator_more.ServerActionView.as_view()),
    path("api/operator/dns/", operator_more.DnsView.as_view()),
    path("api/operator/logs/", operator_more.PlatformLogsView.as_view()),
    path("api/operator/contact/", operator_more.ContactMessagesView.as_view()),
    path("api/operator/contact/<uuid:message_id>/", operator_more.ContactMessagesView.as_view()),
    path("api/operator/test-email/", operator_more.TestEmailView.as_view()),
    path("api/operator/projects/<uuid:project_id>/version/", operator_more.ProjectVersionOverrideView.as_view()),
    path("api/operator/tickets/", operator_more.TicketsView.as_view()),
    path("api/operator/tickets/<uuid:ticket_id>/", operator_more.TicketDetailView.as_view()),
    path("api/operator/tickets/<uuid:ticket_id>/reply/", operator_more.TicketReplyView.as_view()),
    path("api/operator/tickets/<uuid:ticket_id>/assign/", operator_more.TicketAssignView.as_view()),
    path("api/auth/", include("accounts.urls")),
    path("api/github/", include("github_integration.urls")),
    path("api/branding/", include("branding.urls")),
    path("api/billing/", include("billing.urls")),
    path("api/infrastructure/", include("infrastructure.urls")),
    path("api/projects/", include("projects.urls")),
    path("api/environments/", include("environments.urls")),
    path("api/support/", include("support.urls")),
    path("api/notifications/", include("notifications.urls")),
    path("api/webhooks/github/", GitHubWebhookView.as_view(), name="webhook-github"),
    # docs/dev/14-payment-providers.md: one generic endpoint, provider
    # dispatched by slug -- /api/webhooks/stripe/, later /api/webhooks/<other>/.
    path("api/webhooks/<str:provider>/", PaymentWebhookView.as_view(), name="webhook-payment"),
]

# Uploaded branding pictures (logo, favicon, share image, team photos). They are few, small and public, so Django serves them itself and an
# install needs no extra web server. Only this folder: nothing else under MEDIA_ROOT is ever public.
urlpatterns += [path("favicon.ico", lambda request: redirect(f"{settings.FRONTEND_URL.rstrip('/')}/favicon.svg"))]
urlpatterns += [path("media/branding/<path:path>", serve, {"document_root": settings.MEDIA_ROOT / "branding"})]

from django.conf import settings
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from branding.email_delivery import send_platform_email
from branding.models import BrandConfig, DatabaseOption, SourceStack, StackConfig
from branding.serializers import (
    BrandConfigSerializer,
    ContactMessageSerializer,
    DatabaseOptionSerializer,
    StackConfigSerializer,
)


class BrandingView(APIView):
    """
    docs/dev/04-api-reference.md + docs/dev/11-branding-and-white-label.md:
    public, unauthenticated. The frontend fetches this once at load rather
    than hardcoding any brand values.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        config = BrandConfig.objects.first()
        if not config:
            return Response(
                {
                    "product_name": "Runcify",
                    "hero_title": "",
                    "hero_subtitle": "",
                    "faqs": [],
                    "features": [],
                    "comparison": {"names": [], "rows": []},
                    "github_login_enabled": bool(settings.GITHUB_APP_CLIENT_ID and settings.GITHUB_APP_CLIENT_SECRET),
                    "site_url": (settings.SITE_URL or settings.FRONTEND_URL).rstrip("/"),
                    "console_url": settings.FRONTEND_URL.rstrip("/"),
                    "logo_url": "",
                    "favicon_url": "",
                    "primary_color": "#e4491b",
                    "support_email": "support@runcify.com",
                    "default_environment_domain": "apps.runcify.com",
                    "google_oauth_enabled": False,
                    "google_oauth_client_id": "",
                    "currency_code": "USD",
                    "trial_days": 7,
                    "seo_title": "Runcify — Modern Developer PaaS for Odoo, Node.js, Python & Docker",
                    "seo_description": "Deploy Odoo, Node.js, Django, and Docker applications with git-push simplicity. Production & staging environments, automated backups with one-click staging refresh, real-time monitoring, and restricted SSH access.",
                    "seo_keywords": "odoo hosting, odoo sh alternative, nodejs paas, django hosting, fastapi cloud, docker deployment platform, git push deploy, automated backups",
                    "google_analytics_id": "", "google_tag_manager_id": "", "meta_pixel_id": "",
                    "seo_og_image_url": "",
                    "social_links": [],
                    "footer_links": [],
                    "footer_tagline": "",
                    "copyright_name": "",
                    "seo_twitter_handle": "",
                    "team_kicker": "",
                    "team_title": "",
                    "team_intro": "",
                    "contact_kicker": "",
                    "contact_title": "",
                    "contact_intro": "",
                    "contact_response_text": "",
                    "contact_enterprise_title": "",
                    "contact_enterprise_text": "",
                    "team_members": [],
                    "terms_of_service": "",
                    "privacy_policy": "",
                }
            )
        return Response(BrandConfigSerializer(config, context={"request": request}).data)


class StackCatalogView(APIView):
    """
    Public stack catalog for the deploy form. Operators control these rows
    from Django Admin: enable/disable stacks, labels, subtitles, and versions.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        staff = bool(request.user and request.user.is_authenticated and request.user.is_staff)
        own = [
            {"stack": f"source:{s.key}", "label": s.label, "subtitle": s.subtitle, "versions": s.version_names, "allowed_database_keys": [s.database], "default_database_key": s.database,
             "is_active": True, "staff_only": s.staff_only, "regions": [], "logo_url": request.build_absolute_uri(s.logo.url) if s.logo else ""}
            for s in SourceStack.objects.filter(is_active=True) if staff or not s.staff_only
        ]
        rows = StackConfig.objects.filter(is_active=True).prefetch_related("regions")
        if rows.exists():
            if not staff:
                rows = rows.filter(staff_only=False)
            return Response({"results": [*StackConfigSerializer(rows, many=True, context={"request": request}).data, *own]})
        return Response(
            {
                "results": [
                    {"stack": "node", "label": "Node.js", "subtitle": "Any modern JS app", "versions": ["22", "20", "18"], "allowed_database_keys": ["none", "postgres", "mysql", "mariadb", "mongodb", "valkey", "minio", "external"], "default_database_key": "none", "is_active": True},
                    {"stack": "odoo", "label": "Odoo", "subtitle": "Community and Enterprise", "versions": ["17", "18", "19", "20"], "allowed_database_keys": ["postgres"], "default_database_key": "postgres", "is_active": True},
                    {"stack": "python_django", "label": "Django", "subtitle": "Python web framework", "versions": ["5.2", "5.1", "5.0", "4.2"], "allowed_database_keys": ["none", "postgres", "mysql", "mariadb", "valkey", "minio", "external"], "default_database_key": "postgres", "is_active": True},
                    {"stack": "python_fastapi", "label": "FastAPI", "subtitle": "Python async API", "versions": ["python-3.13", "python-3.12"], "allowed_database_keys": ["none", "postgres", "mysql", "mariadb", "mongodb", "valkey", "minio", "external"], "default_database_key": "postgres", "is_active": True},
                    {"stack": "python_flask", "label": "Flask", "subtitle": "Python microframework", "versions": ["python-3.13", "python-3.12"], "allowed_database_keys": ["none", "postgres", "mysql", "mariadb", "mongodb", "valkey", "minio", "external"], "default_database_key": "postgres", "is_active": True},
                    {"stack": "dockerfile", "label": "Dockerfile", "subtitle": "Bring your own image", "versions": [], "allowed_database_keys": ["none", "postgres", "mysql", "mariadb", "mongodb", "valkey", "minio", "external"], "default_database_key": "none", "is_active": True},
                    *own,
                ]
            }
        )


class DatabaseCatalogView(APIView):
    """Public database catalog for the deploy form, controlled in Django Admin."""

    permission_classes = [AllowAny]

    DEFAULTS = [
        {"key": "none", "label": "No database", "description": "Frontend-only apps or services that connect externally through environment variables.", "supported_stacks": ["node", "python_django", "python_fastapi", "python_flask", "dockerfile"], "is_active": True},
        {"key": "postgres", "label": "PostgreSQL", "description": "Default relational database for Odoo, Django, FastAPI, Flask, and Node apps.", "supported_stacks": [], "is_active": True},
        {"key": "mysql", "label": "MySQL", "description": "Open-source relational database for apps that expect MySQL.", "supported_stacks": ["node", "python_django", "python_fastapi", "python_flask", "dockerfile"], "is_active": True},
        {"key": "mariadb", "label": "MariaDB", "description": "Open-source MySQL-compatible relational database.", "supported_stacks": ["node", "python_django", "python_fastapi", "python_flask", "dockerfile"], "is_active": True},
        {"key": "mongodb", "label": "MongoDB Community", "description": "Document database for apps that need MongoDB-compatible storage.", "supported_stacks": ["node", "python_fastapi", "python_flask", "dockerfile"], "is_active": True},
        {"key": "valkey", "label": "Valkey", "description": "Open-source Redis-compatible cache, queue, and session store.", "supported_stacks": ["node", "python_django", "python_fastapi", "python_flask", "dockerfile"], "is_active": True},
        {"key": "minio", "label": "MinIO object storage", "description": "Open-source S3-compatible object storage for files and media.", "supported_stacks": ["node", "python_django", "python_fastapi", "python_flask", "dockerfile"], "is_active": True},
        {"key": "external", "label": "External database via environment variables", "description": "Use DATABASE_URL, MONGO_URL, FIRESTORE_* or another provider variable in Environment Settings.", "supported_stacks": [], "is_active": True},
    ]

    def get(self, request):
        rows = DatabaseOption.objects.filter(is_active=True)
        if rows.exists():
            return Response({"results": DatabaseOptionSerializer(rows, many=True).data})
        return Response({"results": self.DEFAULTS})


class ContactMessageView(APIView):
    """
    Public website contact form. Always persists the submission (visible
    under Ops Panel -> Contact messages) so nothing is lost if
    support_email/EmailConfig isn't set up -- the notification email to
    support_email is a best-effort extra, not the record of truth.
    """

    permission_classes = [AllowAny]
    throttle_scope = "contact_form"

    def post(self, request):
        serializer = ContactMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        message = serializer.save()

        brand = BrandConfig.objects.first()
        to_email = brand.support_email if brand and brand.support_email else ""
        product_name = brand.product_name if brand else "Runcify"
        if to_email:
            try:
                delivered = send_platform_email(
                    to_email,
                    f"New {product_name} contact message from {data['name']}",
                    "\n".join(
                        [
                            f"Name: {data['name']}",
                            f"Email: {data['email']}",
                            "",
                            data["message"],
                        ]
                    ),
                )
            except Exception:
                delivered = False  # the message is saved either way; an Ops Panel user still sees it.
            if delivered:
                message.notified = True
                message.save(update_fields=["notified"])
        return Response({"sent": True})

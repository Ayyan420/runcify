"""System health: the things an operator should look at, each with a plain sentence and where to fix it.

Used by the admin home page and the in-app staff console. severity: "fix" (act on it), "note" (good to know), "ok" (passing).
Every check is a real look at the live settings and tables, never a guess."""
from datetime import timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

DEV_SECRET = "dev-insecure-key-change-me"
DEV_FIELD_KEY = "_e8NqiTTalZXE_8ysHvUoMMMhJx03EvOvC7Pvs0uSIA="


def _url(name):
    try:
        return reverse(name)
    except Exception:  # noqa: BLE001
        return ""


def checks() -> list[dict]:
    from billing.models import ManualPaymentMethod, Plan
    from branding.models import BrandConfig, EmailConfig, PlatformConfig
    from core.heartbeat import stale_jobs
    from infrastructure.models import DeploymentRegion, Server

    out = []

    def add(severity, title, detail="", fix="", url=""):
        out.append({"severity": severity, "title": title, "detail": detail, "fix": fix, "url": url})

    brand, email, platform = BrandConfig.objects.first(), EmailConfig.objects.first(), PlatformConfig.objects.first()

    if settings.DEBUG:
        add("fix", "Debug mode is on", "Error pages show internal details and security features are relaxed.", "Set DEBUG=False in the environment.")
    else:
        add("ok", "Debug mode is off")
    if settings.SECRET_KEY == DEV_SECRET:
        add("fix", "The signing key is the public default", "Anyone can forge sessions.", "Set DJANGO_SECRET_KEY to a long random value.")
    else:
        add("ok", "Own signing key")
    if settings.FIELD_ENCRYPTION_KEY == DEV_FIELD_KEY:
        add("fix", "The encryption key is the public default", "Stored tokens and secrets are readable by anyone with the database.", "Set FIELD_ENCRYPTION_KEY and back it up.")
    else:
        add("ok", "Own encryption key")
    if not (email and email.enabled and email.provider != "console"):
        add("fix", "Outgoing email is not set up", "Sign-up codes, staff sign-in codes, invoices and alerts cannot reach people.", "Set it up under Email configuration, then send a test email.", _url("admin:branding_emailconfig_changelist"))
    else:
        add("ok", "Outgoing email is set up")
    if not (brand and brand.product_name and brand.support_email):
        add("fix", "Product name or support email is missing", "Customers need somewhere to write to.", "Fill in Brand configuration.", _url("admin:branding_brandconfig_changelist"))
    else:
        add("ok", "Brand and support email set")
    if not (brand and brand.terms_of_service and brand.privacy_policy):
        add("fix", "Terms and Privacy Policy are empty", "You need your own reviewed text before taking customers.", "Write them in Brand configuration, Legal.", _url("admin:branding_brandconfig_changelist"))
    else:
        add("ok", "Terms and Privacy Policy written")
    if getattr(settings, "DEFAULT_ENVIRONMENT_DOMAIN", "apps.example.com") == "apps.example.com" and not (brand and brand.default_environment_domain not in ("", "apps.example.com")):
        add("fix", "The free-address domain is still apps.example.com", "Project addresses would not resolve.", "Set DEFAULT_ENVIRONMENT_DOMAIN or the default domain in Brand configuration, and add a wildcard DNS record.", _url("admin:branding_brandconfig_changelist"))
    else:
        add("ok", "Free-address domain set")
    if not Plan.objects.filter(is_active=True).exists():
        add("fix", "There is no active plan", "Customers cannot buy anything.", "Run setup_runcify or add a plan.", _url("admin:billing_plan_changelist"))
    else:
        add("ok", "Plans available")
    if not DeploymentRegion.objects.filter(is_active=True).exists():
        add("fix", "There is no active region", "Customers cannot pick where to run.", "Add a region.", _url("admin:infrastructure_deploymentregion_changelist"))
    if not Server.objects.filter(status="active").exists():
        add("fix", "No server is online", "Apps have nowhere to run.", "Add a server.", _url("admin:infrastructure_server_changelist"))
    else:
        add("ok", "A server is online")
    if not (settings.STRIPE_SECRET_KEY and settings.STRIPE_WEBHOOK_SECRET) and not ManualPaymentMethod.objects.filter(is_active=True).exists():
        add("fix", "No way to pay", "Neither card keys nor a bank-transfer method is set.", "Add a bank-transfer method or the Stripe keys.", _url("admin:billing_manualpaymentmethod_changelist"))
    else:
        add("ok", "A payment method is available")
    if getattr(platform, "backup_target", "local_directory") in ("", "local_directory"):
        add("fix", "Backups stay on the same server", "A lost server loses its backups too.", "Choose S3-compatible storage or Google Drive in Platform configuration.", _url("admin:branding_platformconfig_changelist"))
    else:
        add("ok", "Backups go off the server")
    if not settings.GITHUB_APP_ID:
        add("note", "The GitHub App is not connected", "Customers cannot import repositories until it is.", "Create the App and set its keys (docs/install/07-secrets-and-integrations.md).")
    else:
        add("ok", "GitHub App connected")
    if settings.DEPLOYMENT_ENGINE == "fake":
        add("fix", "The deploy engine is the simulator", "Nothing is really deployed.", "Set DEPLOYMENT_ENGINE=docker.")
    if getattr(settings, "ALLOW_CLOUD_PROVISIONING", False):
        add("note", "The platform may create cloud servers, and so spend money", "Only a person with admin access can start one.", "Switch off with ALLOW_CLOUD_PROVISIONING=False.")
    late = stale_jobs()
    if late:
        add("fix", "Scheduled jobs are late", ", ".join(n.rsplit(".", 1)[-1] for n, _ in late), "Is celery beat and the worker running?", _url("admin:core_jobheartbeat_changelist"))
    else:
        add("ok", "Scheduled jobs are running")
    order = {"fix": 0, "note": 1, "ok": 2}
    return sorted(out, key=lambda c: order[c["severity"]])

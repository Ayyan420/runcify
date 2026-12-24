"""
Django settings for the Runcify backend.
See docs/dev/02-local-dev-setup.md and docs/install/07-secrets-and-integrations.md
for what each environment variable means and how to set it in each context.
"""

import sys
from datetime import timedelta
from pathlib import Path

from decouple import Csv, config
from django.urls import reverse_lazy

BASE_DIR = Path(__file__).resolve().parent.parent

_DEV_SECRET_KEY = "dev-insecure-key-change-me"
_DEV_FIELD_KEY = "_e8NqiTTalZXE_8ysHvUoMMMhJx03EvOvC7Pvs0uSIA="
SECRET_KEY = config("DJANGO_SECRET_KEY", default=_DEV_SECRET_KEY)
# Defaulting to True here would mean a deploy that forgets to set DEBUG
# explicitly silently runs in debug mode in production (stack traces with
# secrets/source to any visitor) -- the safe default is off, and local dev
# already sets DEBUG=True explicitly in backend/.env.
DEBUG = config("DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1", cast=Csv())

# encrypted_model_fields requires a urlsafe base64 Fernet key --
# generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
FIELD_ENCRYPTION_KEY = config("FIELD_ENCRYPTION_KEY", default=_DEV_FIELD_KEY)

# Secure by default: the development fallbacks above are public (they are in
# this repository), so a deployment running with DEBUG off must supply its own.
if not DEBUG:
    from django.core.exceptions import ImproperlyConfigured

    _missing = [
        name
        for name, value, dev in (
            ("DJANGO_SECRET_KEY", SECRET_KEY, _DEV_SECRET_KEY),
            ("FIELD_ENCRYPTION_KEY", FIELD_ENCRYPTION_KEY, _DEV_FIELD_KEY),
        )
        if value == dev
    ]
    if _missing:
        raise ImproperlyConfigured(
            "Refusing to start with DEBUG off: set " + " and ".join(_missing) + " to your own secret value(s). "
            "Generate a Fernet key with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )

# Django's production checklist (manage.py check --deploy) items that have
# a safe code-level default: off in local dev (DEBUG=True over plain
# http://localhost), on the moment DEBUG is off. A real deploy sitting
# behind a TLS-terminating proxy (Coolify's Traefik, in our case) also
# needs SECURE_PROXY_SSL_HEADER so Django can tell the original request
# was HTTPS even though the proxy hands it off over plain HTTP internally.
SECURE_SSL_REDIRECT = config("SECURE_SSL_REDIRECT", default=not DEBUG, cast=bool)
SESSION_COOKIE_SECURE = config("SESSION_COOKIE_SECURE", default=not DEBUG, cast=bool)
CSRF_COOKIE_SECURE = config("CSRF_COOKIE_SECURE", default=not DEBUG, cast=bool)
SECURE_HSTS_SECONDS = config("SECURE_HSTS_SECONDS", default=0 if DEBUG else 31536000, cast=int)
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = not DEBUG
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Only True when every request comes through Cloudflare (orange cloud): then its header says who the visitor is.
BEHIND_CLOUDFLARE = config("BEHIND_CLOUDFLARE", default=False, cast=bool)

INSTALLED_APPS = [
    # Must come before django.contrib.admin -- it overrides admin templates.
    "unfold",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "corsheaders",
    "encrypted_model_fields",
    # Runcify apps
    "core",
    "accounts",
    "workspaces",
    "projects",
    "environments",
    "billing",
    "github_integration",
    "branding",
    "audit",
    "infrastructure",
    "notifications",
    "support",
]

MIDDLEWARE = [
    "environments.waker.WakeOnVisitMiddleware",  # no-op unless WAKE_ON_VISIT=True
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves the admin panel's own CSS and JavaScript when DEBUG is off
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # accounts/mfa.py: gates every /admin/ request behind an emailed code,
    # once per session -- must come after AuthenticationMiddleware (needs
    # request.user) and before anything that assumes a fully-trusted staff session.
    "accounts.mfa.StaffMFAMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "runcify.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # templates/admin/index.html overrides Unfold's own default admin
        # home page with the real-data KPI dashboard in core/dashboard.py.
        # Must be a filesystem DIRS entry, not an app's own templates/ dir:
        # the app_directories loader resolves by INSTALLED_APPS order, and
        # "unfold" is deliberately listed first (it overrides the built-in
        # admin templates) -- so any of our apps' own admin/index.html
        # would lose to Unfold's, not override it. The filesystem loader
        # is checked before app_directories regardless of app order.
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "runcify.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": config("POSTGRES_DB", default="runcify"),
        "USER": config("POSTGRES_USER", default="runcify"),
        "PASSWORD": config("POSTGRES_PASSWORD", default="runcify"),
        "HOST": config("POSTGRES_HOST", default="localhost"),
        "PORT": config("POSTGRES_PORT", default="5432"),
        # Several test runs can go side by side, each with its own database: TEST_DB_NAME=test_a manage.py test billing
        "TEST": {"NAME": config("TEST_DB_NAME", default="") or None},
    }
}

if "test" in sys.argv:
    # Production-strength hashing makes every test login cost a good part of a second and checks nothing here.
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"  # filled by collectstatic when the image is built
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
# Payment receipts: never served publicly, only through an authenticated view.
PRIVATE_MEDIA_ROOT = config("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private_media"))
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "accounts.staff_session.Authentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_PAGINATION_CLASS": "core.pagination.CreatedAtCursorPagination",
    "PAGE_SIZE": 20,
    # No rate limiting existed anywhere in this codebase before -- every
    # unauthenticated endpoint (email OTP request/verify, login, signup,
    # password reset, the public contact form) could be hit without limit.
    # core.otp.verify_otp's own 5-attempt lockout only protects the OTP
    # *code* from brute force; it does nothing to stop someone hammering
    # the *request* endpoint itself (spamming a victim's inbox, or the
    # login/signup endpoints for credential stuffing). This default is a
    # generous baseline for normal API usage everywhere else; the
    # genuinely sensitive endpoints get their own much tighter
    # ScopedRateThrottle scopes below, applied per-view.
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.ScopedRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": "100/minute",
        "user": "300/minute",
        "otp_request": "5/hour",
        "otp_verify": "10/hour",
        "auth": "10/minute",
        "contact_form": "5/hour",
        "payment_submit": "20/hour",
        "support_write": "40/hour",
    },
}

TEST_RUNNER = "core.test_runner.Runner"

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "CHECK_REVOKE_TOKEN": True,  # a new password ends every session that was made with the old one
}

CORS_ALLOWED_ORIGINS = config(
    "CORS_ALLOWED_ORIGINS", default="http://localhost:5173", cast=Csv()
)
CORS_ALLOWED_ORIGIN_REGEXES = config(
    "CORS_ALLOWED_ORIGIN_REGEXES",
    default=r"^http://localhost:517[0-9]$,^http://127\.0\.0\.1:517[0-9]$",
    cast=Csv(),
)

# Real Redis/Valkey everywhere except test runs -- core.otp (email OTP
# codes, sensitive-action approval) and DRF's throttle classes (added
# alongside REST_FRAMEWORK above) both store their state here. Under
# `manage.py test`, this must NOT be the same real cache the dev server
# uses: DRF throttles by client IP by default, Django's test client always
# uses the same IP, and cache state isn't part of the transactional
# per-test rollback -- so real requests made against the dev server during
# manual testing bleed into the next `manage.py test` run's throttle
# counters (and vice versa), causing failures that have nothing to do with
# what the test actually checks. LocMemCache is process-local and starts
# empty every run.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
    if "test" in sys.argv
    else {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": config("VALKEY_URL", default="redis://localhost:6379/1"),
    }
}

# Celery -- docs/dev/01-architecture-overview.md: deploys/backups/expiry
# run here, never inline in a request.
CELERY_BROKER_URL = config("VALKEY_URL", default="redis://localhost:6379/0")
CELERY_RESULT_BACKEND = config("VALKEY_URL", default="redis://localhost:6379/0")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_TIMEZONE = "UTC"

# Deployment engine -- docs/dev/05-deployment-engine-adapter.md
DEPLOYMENT_ENGINE = config("DEPLOYMENT_ENGINE", default="fake")
if not DEBUG and DEPLOYMENT_ENGINE == "fake" and not config("ALLOW_FAKE_ENGINE", default=False, cast=bool):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "DEPLOYMENT_ENGINE=fake only simulates deploys. Set a real engine, or ALLOW_FAKE_ENGINE=True for a demo."
    )

# Restricted SSH shell gateway -- docs/dev/19-restricted-shell.md.
# 127.0.0.1 by default deliberately: this is the address the dashboard
# tells customers to `ssh` to, and until it sits behind a real bastion
# host with its own public IP/DNS, defaulting to anything else would be
# advertising a connection that doesn't work.
SSH_GATEWAY_HOST = config("SSH_GATEWAY_HOST", default="127.0.0.1")
SSH_GATEWAY_PORT = config("SSH_GATEWAY_PORT", default=2222, cast=int)

# Embedded browser terminal gateway (manage.py runtermd) -- the dashboard's
# Shell tab connects here directly via WebSocket, ticket-authenticated.
# Same 127.0.0.1-by-default reasoning as SSH_GATEWAY_HOST above.
TERM_GATEWAY_HOST = config("TERM_GATEWAY_HOST", default="127.0.0.1")
TERM_GATEWAY_PORT = config("TERM_GATEWAY_PORT", default=2223, cast=int)
# Address the BROWSER uses to reach the shell gateway. Empty = ws://TERM_GATEWAY_HOST:PORT, which only works
# when the browser runs on the same machine (local development). In production set it to a wss:// URL
# routed to the gateway, for example wss://paas.example.com/ws/term/ (docker-compose.prod.yml does).
TERM_GATEWAY_PUBLIC_URL = config("TERM_GATEWAY_PUBLIC_URL", default="")

# GitHub App -- docs/install/07-secrets-and-integrations.md
GITHUB_APP_ID = config("GITHUB_APP_ID", default="")
GITHUB_APP_SLUG = config("GITHUB_APP_SLUG", default="")
GITHUB_APP_PRIVATE_KEY = config("GITHUB_APP_PRIVATE_KEY", default="")
GITHUB_APP_WEBHOOK_SECRET = config("GITHUB_APP_WEBHOOK_SECRET", default="")
GITHUB_APP_CLIENT_ID = config("GITHUB_APP_CLIENT_ID", default="")
GITHUB_APP_CLIENT_SECRET = config("GITHUB_APP_CLIENT_SECRET", default="")
# Backups are AES-256-GCM encrypted. Defaults to a key derived from FIELD_ENCRYPTION_KEY; set your own to separate the two.
BACKUP_ENCRYPTION_KEY = config("BACKUP_ENCRYPTION_KEY", default="")
# Traefik JSON access log the worker reads for request rate and slow routes (environments/accesslog.py). Empty = off.
# Start a sleeping site when someone opens its address (docs/dev/24-wake-on-visit.md).
WAKE_ON_VISIT = config("WAKE_ON_VISIT", default=False, cast=bool)
TRAEFIK_ACCESS_LOG = config("TRAEFIK_ACCESS_LOG", default="")
BACKUP_LOCAL_DIR = config("BACKUP_LOCAL_DIR", default=str(BASE_DIR / "backups"))

# Cloud server provisioning spends real money, so it is off until an operator switches it on.
ALLOW_CLOUD_PROVISIONING = config("ALLOW_CLOUD_PROVISIONING", default=False, cast=bool)
# Weekly whole-server snapshots of cloud-provisioned servers (costs provider storage); keeps the newest AUTO_SNAPSHOT_KEEP per server.
AUTO_SERVER_SNAPSHOTS = config("AUTO_SERVER_SNAPSHOTS", default=False, cast=bool)
AUTO_SNAPSHOT_KEEP = config("AUTO_SNAPSHOT_KEEP", default=3, cast=int)
PROVISION_SSH_KEY_PATH = config("PROVISION_SSH_KEY_PATH", default="")  # private key; its .pub is installed on new servers. Empty = one is made in SERVER_KEYS_DIR.
SERVER_KEYS_DIR = config("SERVER_KEYS_DIR", default=str(BASE_DIR / "server_keys"))

# Free environment addresses are <name>.<this domain> unless Branding sets its own.
DEFAULT_ENVIRONMENT_DOMAIN = config("DEFAULT_ENVIRONMENT_DOMAIN", default="apps.example.com")
# Direct visits to /admin/login/ carry no ?next=, so without this staff land on a 404 (/accounts/profile/).
LOGIN_REDIRECT_URL = "/admin/"
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:5173")
# The public website can have an address of its own (SITE_DOMAIN in .env). Empty: website and console share FRONTEND_URL.
SITE_URL = config("SITE_URL", default="")

# environments/odoo_tasks.py builds each Odoo project's Dockerfile
# straight from the real, public, always-available official odoo:X.0
# image -- X is the project's own stack_version (StackConfig.versions,
# e.g. "17"/"18"/"19"), so no custom pre-built base image, no container
# registry, and no per-version operator setup step is needed at all. This
# is only the fallback for a project that somehow has no stack_version
# set (shouldn't happen for a real signup).
ODOO_DEFAULT_VERSION = config("ODOO_DEFAULT_VERSION", default="17")

# docs/install/04-deployment-engine-setup.md: the public half of the SSH
# keypair registered in Coolify (security/keys, COOLIFY_DEPLOY_PRIVATE_KEY_UUID
# below) as a read-only deploy key on each customer's private repo -- lets
# CoolifyEngine git-clone repos that were never made public.
COOLIFY_DEPLOY_PUBLIC_KEY = config("COOLIFY_DEPLOY_PUBLIC_KEY", default="")
COOLIFY_DEPLOY_PRIVATE_KEY_UUID = config("COOLIFY_DEPLOY_PRIVATE_KEY_UUID", default="")

# Google OAuth -- customer login/signup provider. OAuth secrets still live
# outside the database; BrandConfig only controls whether the provider is
# visible in the UI.
GOOGLE_OAUTH_CLIENT_ID = config("GOOGLE_OAUTH_CLIENT_ID", default="")
GOOGLE_OAUTH_CLIENT_SECRET = config("GOOGLE_OAUTH_CLIENT_SECRET", default="")

# Stripe -- docs/install/07-secrets-and-integrations.md
STRIPE_SECRET_KEY = config("STRIPE_SECRET_KEY", default="")
STRIPE_WEBHOOK_SECRET = config("STRIPE_WEBHOOK_SECRET", default="")

# django-unfold: the Ops Panel's (Django Admin) theme. Purely cosmetic --
# has no bearing on the customer-facing app, which never touches /admin/.
# Forced to light mode with a warm emerald accent (was an unforced
# light/dark/system switcher defaulting to a stark violet-on-black look
# whenever the operator's OS preferred dark) -- a calmer, friendlier
# admin surface, deliberately distinct from the customer app's own indigo
# brand color so the two are never visually confused.
def _nav(title, icon, viewname):
    return {"title": title, "icon": icon, "link": reverse_lazy(viewname)}


from django.templatetags.static import static  # noqa: E402

UNFOLD = {
    "SITE_TITLE": "Runcify Ops",
    "SITE_HEADER": "Runcify Ops Panel",
    "SITE_SYMBOL": "rocket_launch",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    "THEME": "light",
    # Search anything from one box (Ctrl/Cmd+K): pages and, with search_models, the records of every model that has search_fields.
    "COMMAND": {"search_models": True, "show_history": True},
    "STYLES": [lambda request: static("admin-theme.css")],
    "LOGIN": {"image": lambda request: static("admin-login.svg")},
    "COLORS": {
        "primary": {
            "50": "254 242 236", "100": "253 228 214", "200": "251 200 174",
            "300": "248 161 120", "400": "240 119 72", "500": "228 73 27",
            "600": "193 55 17", "700": "156 44 16", "800": "125 40 18",
            "900": "104 36 18", "950": "57 17 7",
        },
    },
    # core/dashboard.py: replaces the default flat app/model list with a
    # real-data KPI dashboard (templates/admin/index.html).
    "DASHBOARD_CALLBACK": "core.dashboard.dashboard_callback",
    # Groups the sidebar by what an operator is actually looking for,
    # instead of Django's default alphabetical-by-app-label list -- e.g.
    # "environments" (app label) and "projects" would otherwise sit far
    # apart even though they're the same concern day to day.
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": True,
        "navigation": [
            {
                "title": "Overview",
                "items": [
                    _nav("Dashboard", "space_dashboard", "admin:index"),
                ],
            },
            {
                "title": "Accounts & access",
                "collapsible": True,
                "items": [
                    _nav("Users", "person", "admin:accounts_user_changelist"),
                    _nav("SSH public keys", "key", "admin:accounts_sshpublickey_changelist"),
                    _nav("Groups", "group", "admin:auth_group_changelist"),
                    _nav("Workspaces", "corporate_fare", "admin:workspaces_workspace_changelist"),
                ],
            },
            {
                "title": "Projects & environments",
                "collapsible": True,
                "items": [
                    _nav("Projects", "deployed_code", "admin:projects_project_changelist"),
                    _nav("Project members", "groups", "admin:projects_projectmember_changelist"),
                    _nav("Project invitations", "mail", "admin:projects_projectinvitation_changelist"),
                    _nav("Custom roles", "admin_panel_settings", "admin:projects_customrole_changelist"),
                    _nav("Environments", "layers", "admin:environments_environment_changelist"),
                    _nav("Deployments", "rocket_launch", "admin:environments_deployment_changelist"),
                    _nav("Domains", "public", "admin:environments_domain_changelist"),
                    _nav("Secrets", "lock", "admin:environments_secret_changelist"),
                    _nav("Backups", "backup", "admin:environments_backuprecord_changelist"),
                    _nav("Backup access grants", "key", "admin:environments_backupgrant_changelist"),
                    _nav("Backup access requests", "lock_open", "admin:environments_backupaccessrequest_changelist"),
                ],
            },
            {
                "title": "Billing",
                "collapsible": True,
                "items": [
                    _nav("Plans", "sell", "admin:billing_plan_changelist"),
                    _nav("Pricing rules", "price_change", "admin:billing_pricingrule_changelist"),
                    _nav("Subscriptions", "receipt_long", "admin:billing_subscription_changelist"),
                    _nav("Invoices", "payments", "admin:billing_invoice_changelist"),
                    _nav("Invoices from us", "request_quote", "admin:billing_custominvoice_changelist"),
                    _nav("Bank transfer methods", "account_balance", "admin:billing_manualpaymentmethod_changelist"),
                    _nav("Bank transfer payments", "price_check", "admin:billing_manualpayment_changelist"),
                ],
            },
            {
                "title": "Infrastructure",
                "collapsible": True,
                "items": [
                    _nav("Servers", "dns", "admin:infrastructure_server_changelist"),
                    _nav("Server snapshots", "photo_camera", "admin:infrastructure_serversnapshot_changelist"),
                    _nav("Server requests (cloud)", "add_to_queue", "admin:infrastructure_serverprovisionrequest_changelist"),
                    _nav("Cloud provider accounts", "cloud", "admin:infrastructure_cloudprovideraccount_changelist"),
                    _nav("Deployment regions", "map", "admin:infrastructure_deploymentregion_changelist"),
                    _nav("Integration credentials", "vpn_key", "admin:infrastructure_integrationcredential_changelist"),
                    _nav("DNS provider", "language", "admin:infrastructure_dnsprovider_changelist"),
                    _nav("DNS records", "travel_explore", "admin:infrastructure_manageddnsrecord_changelist"),
                    _nav("Odoo Enterprise source", "workspace_premium", "admin:infrastructure_enterprisesource_changelist"),
                ],
            },
            {
                "title": "Integrations",
                "collapsible": True,
                "items": [
                    _nav("GitHub installations", "hub", "admin:github_integration_githubinstallationlink_changelist"),
                ],
            },
            {
                "title": "Branding & platform",
                "collapsible": True,
                "items": [
                    _nav("Platform configuration", "tune", "admin:branding_platformconfig_changelist"),
                    _nav("Brand configuration", "palette", "admin:branding_brandconfig_changelist"),
                    _nav("Email configuration", "mail", "admin:branding_emailconfig_changelist"),
                    _nav("Stack configuration", "code_blocks", "admin:branding_stackconfig_changelist"),
                    _nav("Database options", "database", "admin:branding_databaseoption_changelist"),
                    _nav("Social links", "share", "admin:branding_sociallink_changelist"),
                    _nav("Team members", "badge", "admin:branding_teammember_changelist"),
                    _nav("Contact messages", "forum", "admin:branding_contactmessage_changelist"),
                    _nav("Home page FAQ", "quiz", "admin:branding_faqitem_changelist"),
                    _nav("Help articles", "menu_book", "admin:branding_helparticle_changelist"),
                    _nav("Page SEO", "travel_explore", "admin:branding_pageseo_changelist"),
                    _nav("Home page feature cards", "view_module", "admin:branding_featurecard_changelist"),
                    _nav("Comparison table", "compare", "admin:branding_comparisonrow_changelist"),
                    _nav("Support tickets", "support_agent", "admin:support_ticket_changelist"),
                    _nav("Platform backups", "backup", "admin:branding_platformbackuprecord_changelist"),
                ],
            },
            {
                "title": "Notifications & audit",
                "collapsible": True,
                "items": [
                    _nav("Notifications", "notifications", "admin:notifications_notification_changelist"),
                    _nav("Audit events", "fact_check", "admin:audit_auditevent_changelist"),
                    _nav("E-mail log", "outgoing_mail", "admin:notifications_emaillog_changelist"),
                    _nav("Job heartbeats", "monitor_heart", "admin:core_jobheartbeat_changelist"),
                ],
            },
        ],
    },
}


# -- logs ---------------------------------------------------------------------
# To the normal output (docker compose logs), and the newest lines to Valkey for the staff console (core/platform_logs.py).
PLATFORM_LOGS = config("PLATFORM_LOGS", default=not DEBUG, cast=bool)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}, "text": {"format": "%(message)s"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
        **({"shared": {"class": "core.platform_logs.SharedHandler", "formatter": "text"}} if PLATFORM_LOGS else {}),
    },
    "root": {"handlers": ["console", *(["shared"] if PLATFORM_LOGS else [])], "level": "INFO" if PLATFORM_LOGS else "WARNING"},
    "loggers": {"django.server": {"propagate": False, "handlers": ["console"], "level": "INFO"}, "asyncssh": {"level": "WARNING"}, "botocore": {"level": "WARNING"}, "urllib3": {"level": "WARNING"}, "httpx": {"level": "WARNING"}},
}

"""
Django settings for the Runcify backend.
See docs/dev/02-local-dev-setup.md and docs/install/07-secrets-and-integrations.md
for what each environment variable means and how to set it in each context.
"""

import sys
from datetime import timedelta
from pathlib import Path

from decouple import Csv, config

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config("DJANGO_SECRET_KEY", default="dev-insecure-key-change-me")
# Defaulting to True here would mean a deploy that forgets to set DEBUG
# explicitly silently runs in debug mode in production (stack traces with
# secrets/source to any visitor) -- the safe default is off, and local dev
# already sets DEBUG=True explicitly in backend/.env.
DEBUG = config("DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1", cast=Csv())

# encrypted_model_fields requires a urlsafe base64 Fernet key --
# generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
FIELD_ENCRYPTION_KEY = config(
    "FIELD_ENCRYPTION_KEY", default="_e8NqiTTalZXE_8ysHvUoMMMhJx03EvOvC7Pvs0uSIA="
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
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "runcify.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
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
    }
}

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
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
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
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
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

# GitHub App -- docs/install/07-secrets-and-integrations.md
GITHUB_APP_ID = config("GITHUB_APP_ID", default="")
GITHUB_APP_SLUG = config("GITHUB_APP_SLUG", default="")
GITHUB_APP_PRIVATE_KEY = config("GITHUB_APP_PRIVATE_KEY", default="")
GITHUB_APP_WEBHOOK_SECRET = config("GITHUB_APP_WEBHOOK_SECRET", default="")
GITHUB_APP_CLIENT_ID = config("GITHUB_APP_CLIENT_ID", default="")
GITHUB_APP_CLIENT_SECRET = config("GITHUB_APP_CLIENT_SECRET", default="")
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:5173")

# docs/dev/06-odoo-pipeline.md: an operator builds docker/odoo-base/ once
# per supported Odoo version and pushes each to a registry they control
# (there's no public "runcify/odoo-base" image this SaaS's own code can
# assume exists) -- {version} is filled in from the project's own
# stack_version (environments/odoo_tasks.py), e.g. a project on "18"
# resolves to "runcify/odoo-base:18.0". Before this was templated, every
# Odoo project got the exact same hardcoded 17.0 image regardless of
# which version the customer picked at signup -- StackConfig.versions'
# 17/18/19 choices had no effect on what actually deployed. Building the
# per-version image (docker/odoo-base/Dockerfile now takes a real
# ODOO_VERSION build arg) is still a manual, one-time-per-version operator
# step -- adding "20" to StackConfig.versions alone does not build it.
ODOO_BASE_IMAGE_TEMPLATE = config("ODOO_BASE_IMAGE_TEMPLATE", default="runcify/odoo-base:{version}.0")
# Fallback when a project somehow has no stack_version at all (shouldn't
# happen for a real signup, but keeps existing rows from a version before
# stack_version was required from breaking outright).
ODOO_BASE_IMAGE = config("ODOO_BASE_IMAGE", default="runcify/odoo-base:17.0")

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
UNFOLD = {
    "SITE_TITLE": "Runcify Ops",
    "SITE_HEADER": "Runcify Ops Panel",
    "SITE_SYMBOL": "rocket_launch",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    "COLORS": {
        "primary": {
            "50": "238 240 255", "100": "224 227 255", "200": "199 205 255",
            "300": "163 172 255", "400": "129 140 248", "500": "99 102 241",
            "600": "79 70 229", "700": "67 56 202", "800": "55 48 163",
            "900": "49 46 129", "950": "30 27 75",
        },
    },
}

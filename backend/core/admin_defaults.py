"""Makes every admin page searchable and filterable, even ones written without it (and ones a fork adds later).

For each registered model admin that has no search_fields, the plain text columns (names, titles, emails, slugs, notes) become
searchable. Secrets and encrypted columns are never searched. A model admin with no list_filter gets a filter for its yes/no and
choice columns. Anything an admin class sets by hand is left alone. Called once from runcify/urls.py, after every admin is registered."""
from django.contrib import admin
from django.db import models

SKIP_APPS = {"contenttypes", "sessions", "admin", "token_blacklist"}
SECRET_WORDS = ("token", "secret", "password", "key", "hash", "credential", "private", "otp", "code_enc", "_enc")
TEXT = (models.CharField, models.TextField, models.EmailField, models.SlugField)


def _is_secret(field) -> bool:
    return type(field).__name__.startswith("Encrypted") or any(w in field.name.lower() for w in SECRET_WORDS)


def search_fields_for(model) -> list[str]:
    out = []
    for f in model._meta.get_fields():
        if not getattr(f, "concrete", False) or f.many_to_many or f.is_relation:
            continue
        if isinstance(f, TEXT) and not f.choices and not _is_secret(f) and f.max_length != 0 and (getattr(f, "max_length", 0) or 1000) <= 400:
            out.append(f.name)
    # one hop to the people and projects a row belongs to, so "search by customer email" works
    for rel, field in (("user", "email"), ("owner", "email"), ("project", "name"), ("workspace", "name"), ("server", "name")):
        try:
            f = model._meta.get_field(rel)
        except Exception:  # noqa: BLE001
            continue
        if f.is_relation and f.many_to_one and f.related_model is not None:
            try:
                f.related_model._meta.get_field(field)
                out.append(f"{rel}__{field}")
            except Exception:  # noqa: BLE001
                pass
    return out[:8]


def filters_for(model) -> list[str]:
    out = []
    for f in model._meta.get_fields():
        if getattr(f, "concrete", False) and not f.is_relation and (isinstance(f, models.BooleanField) or (f.choices and not _is_secret(f))):
            out.append(f.name)
    return out[:5]


def apply() -> dict:
    changed = {"search": [], "filter": []}
    for model, model_admin in admin.site._registry.items():
        if model._meta.app_label in SKIP_APPS:
            continue
        if not model_admin.search_fields:
            fields = search_fields_for(model)
            if fields:
                model_admin.search_fields = fields
                changed["search"].append(model.__name__)
        if not model_admin.list_filter:
            filters = filters_for(model)
            if filters:
                model_admin.list_filter = filters
                changed["filter"].append(model.__name__)
    return changed

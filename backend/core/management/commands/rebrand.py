"""
Rename the whole product from the command line, in one go.

    python manage.py rebrand --name "Acme Cloud" --support-email help@acme.test --domain apps.acme.test --color "#0EA5E9"
    python manage.py rebrand --name "Acme Cloud" --dry-run        # show what would change, change nothing

It sets the brand (name, support email, default site domain, colour, e-mail "from" name) and replaces the old product name inside
the texts people read: home page headline, feature cards, FAQ, comparison column names, SEO fields, team blurbs and legal text.
Everything it touches can still be edited by hand in the admin afterwards. Code and folder names stay as they are.
"""

import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from branding.models import BrandConfig, ComparisonRow, EmailConfig, FaqItem, FeatureCard, TeamMember

# (model, text fields to rewrite)
TEXT_FIELDS = [
    (BrandConfig, ["hero_title", "hero_subtitle", "comparison_names", "seo_title", "seo_description", "seo_keywords"]),
    (FeatureCard, ["title", "text", "tags"]),
    (FaqItem, ["question", "answer"]),
    (ComparisonRow, ["feature", "detail"]),
    (TeamMember, ["bio"]),
]


def _fields(model, wanted):
    have = {f.name for f in model._meta.get_fields()}
    return [f for f in wanted if f in have]


class Command(BaseCommand):
    help = "Rename the product (brand settings plus the name inside public texts). Safe to run again."

    def add_arguments(self, p):
        p.add_argument("--name", required=True, help="The new product name, e.g. 'Acme Cloud'.")
        p.add_argument("--from-name", default="", help="The old name to replace in texts. Default: the current product name.")
        p.add_argument("--support-email")
        p.add_argument("--domain", help="Default domain for new sites, e.g. apps.acme.test.")
        p.add_argument("--color", help="Primary colour as #RRGGBB.")
        p.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, *a, **o):
        new = o["name"].strip()
        if not new or len(new) > 100:
            raise CommandError("The name must be 1 to 100 characters.")
        if o["color"] and not re.fullmatch(r"#[0-9a-fA-F]{6}", o["color"]):
            raise CommandError("--color must look like #0EA5E9.")
        brand = BrandConfig.objects.first()
        if not brand:
            raise CommandError("No brand yet. Run `manage.py setup_runcify` first.")
        old = (o["from_name"] or brand.product_name or "Runcify").strip()
        pattern = re.compile(re.escape(old), re.IGNORECASE) if old else None
        changes = []

        def rewrite(obj, name):
            value = getattr(obj, name) or ""
            fresh = pattern.sub(new, value) if pattern and value else value
            if fresh != value:
                setattr(obj, name, fresh)
                return True
            return False

        for model, wanted in TEXT_FIELDS:
            for obj in model.objects.all():
                fields = [f for f in _fields(model, wanted) if rewrite(obj, f)]
                if fields:
                    changes.append(f"{model.__name__} #{obj.pk}: {', '.join(fields)}")
                    if not o["dry_run"]:
                        obj.save(update_fields=fields)

        brand = BrandConfig.objects.get(pk=brand.pk)
        simple = {"product_name": new, "support_email": o["support_email"], "default_environment_domain": o["domain"], "primary_color": o["color"]}
        for field, value in simple.items():
            if value and getattr(brand, field) != value:
                changes.append(f"BrandConfig.{field}: {getattr(brand, field)!r} -> {value!r}")
                setattr(brand, field, value)
        if not o["dry_run"]:
            brand.save()
        email = EmailConfig.objects.first()
        if email and email.from_name != new:
            changes.append(f"EmailConfig.from_name: {email.from_name!r} -> {new!r}")
            if not o["dry_run"]:
                email.from_name = new
                email.save(update_fields=["from_name"])

        for line in changes:
            self.stdout.write("  " + line)
        verb = "Would change" if o["dry_run"] else "Changed"
        self.stdout.write(self.style.SUCCESS(f"{verb} {len(changes)} thing(s). The product is now called {new!r}."))
        if o["dry_run"]:
            transaction.set_rollback(True)

from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from branding.models import BrandConfig, ComparisonRow, EmailConfig, FaqItem, FeatureCard


class RebrandTests(TestCase):
    def setUp(self):
        self.brand = BrandConfig.objects.create(product_name="Runcify", support_email="a@b.test", hero_title="Ship with Runcify")
        FaqItem.objects.create(question="What is runcify?", answer="Runcify hosts your apps.")
        FeatureCard.objects.create(title="Why Runcify", text="Fast.")
        ComparisonRow.objects.all().delete()
        ComparisonRow.objects.create(feature="Runcify backups")
        EmailConfig.objects.create(from_name="Runcify", from_email="x@y.test")

    def run_cmd(self, *args):
        out = StringIO()
        call_command("rebrand", *args, stdout=out)
        return out.getvalue()

    def test_renames_brand_and_texts(self):
        self.run_cmd("--name", "Acme Cloud", "--support-email", "help@acme.test", "--domain", "apps.acme.test", "--color", "#0EA5E9")
        self.brand.refresh_from_db()
        self.assertEqual((self.brand.product_name, self.brand.support_email, self.brand.default_environment_domain, self.brand.primary_color), ("Acme Cloud", "help@acme.test", "apps.acme.test", "#0EA5E9"))
        self.assertEqual(self.brand.hero_title, "Ship with Acme Cloud")
        faq = FaqItem.objects.get()
        self.assertEqual((faq.question, faq.answer), ("What is Acme Cloud?", "Acme Cloud hosts your apps."))
        self.assertEqual(FeatureCard.objects.get().title, "Why Acme Cloud")
        self.assertTrue(ComparisonRow.objects.filter(feature="Acme Cloud backups").exists())
        self.assertEqual(EmailConfig.objects.get().from_name, "Acme Cloud")

    def test_dry_run_changes_nothing(self):
        out = self.run_cmd("--name", "Acme Cloud", "--dry-run")
        self.assertIn("Would change", out)
        self.brand.refresh_from_db()
        self.assertEqual(self.brand.product_name, "Runcify")
        self.assertEqual(FaqItem.objects.get().question, "What is runcify?")

    def test_bad_input_is_refused(self):
        with self.assertRaises(CommandError):
            self.run_cmd("--name", "X", "--color", "red")
        BrandConfig.objects.all().delete()
        with self.assertRaises(CommandError):
            self.run_cmd("--name", "X")


class FaviconRouteTests(TestCase):
    def test_quiet_204_without_a_brand_icon_and_redirect_with_one(self):
        self.assertEqual(self.client.get("/favicon.ico").status_code, 204)
        BrandConfig.objects.create(product_name="X", support_email="a@b.test", favicon_url="https://cdn.example.test/f.png")
        r = self.client.get("/favicon.ico")
        self.assertEqual((r.status_code, r["Location"]), (302, "https://cdn.example.test/f.png"))

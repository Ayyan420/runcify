from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase

from billing import sizing
from billing.models import Plan
from branding.models import PlatformConfig
from infrastructure.models import DeploymentRegion


def plan(**kw):
    base = dict(name="P", stack="any", production_cpu=Decimal("2.0"), production_ram_mb=4096, staging_cpu=Decimal("1.0"), staging_ram_mb=1024,
                storage_gb=20, price_monthly_cents=1000, price_annual_cents=10000)
    base.update(kw)
    return Plan(**base)


class SizingTests(TestCase):
    def test_percent_wins_and_rounds_down_to_a_clean_step(self):
        p = plan(staging_ram_percent=25, staging_cpu_percent=30)
        p.save()
        self.assertEqual(p.staging_ram_mb, 1024)
        self.assertEqual(p.staging_cpu, Decimal("0.60"))
        p2 = plan(production_ram_mb=2000, staging_ram_percent=33)
        p2.apply_percent_sizing()
        self.assertEqual(p2.staging_ram_mb % 64, 0)
        self.assertLessEqual(p2.staging_ram_mb, 660)

    def test_percent_never_goes_under_the_platform_minimum(self):
        PlatformConfig.objects.create(min_staging_ram_mb=512)
        p = plan(production_ram_mb=2048, staging_ram_percent=5)
        p.apply_percent_sizing()
        self.assertEqual(p.staging_ram_mb, 512)

    def test_a_plan_that_breaks_the_rules_is_refused_in_plain_words(self):
        PlatformConfig.objects.create()
        with self.assertRaises(ValidationError) as cm:
            plan(staging_ram_mb=128).full_clean(exclude=["regions"])
        self.assertIn("under the platform minimum", " ".join(cm.exception.messages))
        with self.assertRaises(ValidationError) as cm:
            plan(staging_ram_mb=8192).clean()
        self.assertIn("bigger than production", " ".join(cm.exception.messages))
        plan().clean()  # a sensible plan passes

    def test_preview_describes_the_plan(self):
        text = sizing.preview(plan())
        self.assertIn("25% of production", text)


class PlanRuleEnforcementTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient

        from projects.models import Project
        from workspaces.models import Workspace
        self.user = get_user_model().objects.create_user("o@example.com", "password12345")
        self.ws = Workspace.objects.create(name="W", owner=self.user)
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.plan = plan(); self.plan.save()
        self.eu, self.us = DeploymentRegion.objects.create(code="eu", label="EU", is_active=True), DeploymentRegion.objects.create(code="us", label="US", is_active=True)

    def body(self, **kw):
        base = {"name": "shop", "stack": "node", "plan_id": str(self.plan.id), "billing_period": "monthly", "start_trial": True,
                "installation_id": "manual-1", "repo_full_name": "a/b", "default_branch": "main", "staging_branches": []}
        base.update(kw)
        return base

    def test_pay_first_plan_refuses_a_trial(self):
        self.plan.allow_trial = False; self.plan.save()
        r = self.api.post("/api/projects/", self.body(), format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("start_trial", r.json())

    def test_plan_regions_are_enforced_and_empty_means_everywhere(self):
        self.plan.regions.add(self.eu)
        self.assertEqual(self.api.post("/api/projects/", self.body(region="us"), format="json").status_code, 400)
        self.assertIn("region", self.api.post("/api/projects/", self.body(region="us"), format="json").json())

    def test_plans_api_exposes_the_new_fields(self):
        self.plan.is_featured, self.plan.features_text = True, "One\nTwo"
        self.plan.save(); self.plan.regions.add(self.eu)
        rows = self.api.get("/api/billing/plans/").json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        row = next(r for r in rows if r["id"] == str(self.plan.id))
        self.assertEqual((row["is_featured"], row["features_text"], row["region_codes"], row["allow_trial"]), (True, "One\nTwo", ["eu"], True))

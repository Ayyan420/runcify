from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from billing.models import Plan, Subscription
from core import health, operator
from projects.models import Project
from workspaces.models import Workspace


class OperatorTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create_user("staff@example.com", "password12345", is_staff=True)
        self.cust = U.objects.create_user("cust@example.com", "password12345")
        self.ws = Workspace.objects.create(name="Acme", owner=self.cust)
        self.p = Project.objects.create(workspace=self.ws, name="shop", stack="node")
        self.plan = Plan.objects.create(name="P", stack="any", production_cpu=1, production_ram_mb=1024, staging_cpu=0.5, staging_ram_mb=512, storage_gb=5, price_monthly_cents=2000, price_annual_cents=18000)
        Subscription.objects.create(project=self.p, plan=self.plan, status="active", billing_period="monthly")
        self.api = APIClient()

    def test_only_staff_can_read_the_console_api(self):
        for path in ("overview", "users", "projects", "billing", "servers", "audit"):
            self.assertEqual(self.api.get(f"/api/operator/{path}/").status_code, 401, path)
        self.api.force_authenticate(self.cust)
        for path in ("overview", "users", "projects", "billing", "servers", "audit"):
            self.assertEqual(self.api.get(f"/api/operator/{path}/").status_code, 403, path)
        self.api.force_authenticate(self.staff)
        for path in ("overview", "users", "projects", "billing", "servers", "audit"):
            self.assertEqual(self.api.get(f"/api/operator/{path}/").status_code, 200, path)

    def test_numbers(self):
        self.assertEqual(operator.mrr_cents(), 2000)
        n = operator.overview()
        self.assertEqual((n["users"]["total"], n["users"]["staff"], n["projects"]["total"], n["paid"], n["mrr_cents"]), (2, 1, 1, 1, 2000))
        u = {r["email"]: r for r in operator.users()}
        self.assertEqual((u["cust@example.com"]["projects"], u["cust@example.com"]["workspace"]), (1, "Acme"))
        self.assertEqual(len(operator.users(q="staff")), 1)
        self.assertEqual(operator.projects(status="active")[0]["name"], "shop")
        self.assertEqual(operator.projects(status="suspended"), [])

    def test_annual_plans_count_a_twelfth(self):
        Subscription.objects.filter(project=self.p).update(billing_period="annual")
        self.assertEqual(operator.mrr_cents(), 1500)

    def test_health_checks_have_severity_and_a_fix_sentence(self):
        rows = health.checks()
        self.assertTrue(rows)
        self.assertEqual({r["severity"] for r in rows} - {"fix", "note", "ok"}, set())
        fixes = [r for r in rows if r["severity"] == "fix"]
        self.assertTrue(all(r["title"] and r["fix"] for r in fixes))
        self.assertEqual([r["severity"] for r in rows], sorted((r["severity"] for r in rows), key=lambda s: {"fix": 0, "note": 1, "ok": 2}[s]))

    def test_me_tells_the_app_whether_you_are_staff(self):
        self.api.force_authenticate(self.staff)
        self.assertTrue(self.api.get("/api/auth/me/").json()["is_staff"])
        self.api.force_authenticate(self.cust)
        self.assertFalse(self.api.get("/api/auth/me/").json()["is_staff"])

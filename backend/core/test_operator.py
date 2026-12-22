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


class OperatorActionTests(TestCase):
    def setUp(self):
        from environments.models import Deployment, Environment
        U = get_user_model()
        self.staff = U.objects.create_user("staff@example.com", "password12345", is_staff=True)
        self.cust = U.objects.create_user("cust@example.com", "password12345")
        self.boss = U.objects.create_user("boss@example.com", "password12345", is_staff=True)
        self.ws = Workspace.objects.create(name="Acme", owner=self.cust)
        self.p = Project.objects.create(workspace=self.ws, name="shop", stack="node")
        self.plan = Plan.objects.create(name="P", stack="any", production_cpu=1, production_ram_mb=1024, staging_cpu=0.5, staging_ram_mb=512, storage_gb=5, price_monthly_cents=2000, price_annual_cents=18000)
        self.sub = Subscription.objects.create(project=self.p, plan=self.plan, status="trialing", billing_period="monthly")
        self.env = Environment.objects.create(project=self.p, kind="production", branch="main", status="running")
        Deployment.objects.create(environment=self.env, git_commit_sha="a" * 40, status="succeeded", triggered_by="manual")
        self.api = APIClient()
        self.api.force_authenticate(self.staff)

    def test_project_detail_has_everything_the_panel_needs(self):
        d = self.api.get(f"/api/operator/projects/{self.p.id}/").json()
        self.assertEqual((d["name"], d["owner"]["email"], d["subscription"]["plan"], d["environments"][0]["branch"]), ("shop", "cust@example.com", "P", "main"))
        self.assertEqual(d["environments"][0]["last_deploy"]["sha"], "a" * 7)

    def test_customers_cannot_use_any_of_it(self):
        self.api.force_authenticate(self.cust)
        for method, path in (("get", f"/api/operator/projects/{self.p.id}/"), ("post", f"/api/operator/projects/{self.p.id}/trial/"), ("post", f"/api/operator/users/{self.cust.id}/active/"), ("post", "/api/operator/notify/")):
            self.assertEqual(getattr(self.api, method)(path, {}, format="json").status_code, 403, path)

    def test_stop_and_redeploy_are_recorded(self):
        from audit.models import AuditEvent
        r = self.api.post(f"/api/operator/projects/{self.p.id}/env/{self.env.id}/stop/")
        self.assertEqual((r.status_code, r.json()["status"]), (200, "stopped"))
        self.assertTrue(AuditEvent.objects.filter(action="operator.environment_stop", actor_user=self.staff).exists())
        self.assertEqual(self.api.post(f"/api/operator/projects/{self.p.id}/env/{self.env.id}/stop/").status_code, 409)
        self.assertEqual(self.api.post(f"/api/operator/projects/{self.p.id}/env/{self.env.id}/explode/").status_code, 400)

    def test_extend_trial(self):
        self.assertEqual(self.api.post(f"/api/operator/projects/{self.p.id}/trial/", {"days": 0}, format="json").status_code, 400)
        self.assertEqual(self.api.post(f"/api/operator/projects/{self.p.id}/trial/", {"days": 90}, format="json").status_code, 400)
        r = self.api.post(f"/api/operator/projects/{self.p.id}/trial/", {"days": 7}, format="json")
        self.assertEqual(r.status_code, 200)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "trialing")
        self.assertGreater(self.sub.trial_ends_at, timezone_now())

    def test_impersonation_never_targets_staff(self):
        ok = self.api.post(f"/api/operator/users/{self.cust.id}/impersonate/")
        self.assertEqual(ok.status_code, 200)
        self.assertIn("/impersonate/", ok.json()["url"])
        self.assertEqual(self.api.post(f"/api/operator/users/{self.boss.id}/impersonate/").status_code, 409)

    def test_cannot_turn_off_yourself_or_a_superuser(self):
        self.assertEqual(self.api.post(f"/api/operator/users/{self.staff.id}/active/", {"active": False}, format="json").status_code, 409)
        su = get_user_model().objects.create_superuser("root@example.com", "password12345")
        self.assertEqual(self.api.post(f"/api/operator/users/{su.id}/active/", {"active": False}, format="json").status_code, 409)
        r = self.api.post(f"/api/operator/users/{self.cust.id}/active/", {"active": False}, format="json")
        self.assertEqual(r.status_code, 200)
        self.cust.refresh_from_db()
        self.assertFalse(self.cust.is_active)

    def test_user_detail(self):
        d = self.api.get(f"/api/operator/users/{self.cust.id}/").json()
        self.assertEqual((d["email"], d["workspace"], [p["name"] for p in d["projects"]]), ("cust@example.com", "Acme", ["shop"]))

    def test_broadcast_reaches_every_project(self):
        self.assertEqual(self.api.post("/api/operator/notify/", {"title": ""}, format="json").status_code, 400)
        r = self.api.post("/api/operator/notify/", {"title": "Maintenance tonight", "message": "10 minutes"}, format="json")
        self.assertEqual(r.json()["sent_to_projects"], 1)
        from notifications.models import Notification
        self.assertTrue(Notification.objects.filter(project=self.p, title="Maintenance tonight", kind="operator_message").exists())


def timezone_now():
    from django.utils import timezone
    return timezone.now()


class OperatorMoreTests(TestCase):
    def setUp(self):
        from environments.models import BackupAccessRequest, Environment
        from support.models import Ticket
        U = get_user_model()
        self.staff = U.objects.create_user("staff@example.com", "password12345", is_staff=True)
        self.cust = U.objects.create_user("cust@example.com", "password12345")
        self.other = U.objects.create_user("other@example.com", "password12345")
        self.ws = Workspace.objects.create(name="Acme", owner=self.cust)
        Workspace.objects.create(name="Other", owner=self.other)
        self.p = Project.objects.create(workspace=self.ws, name="shop", stack="node")
        self.plan = Plan.objects.create(name="P", stack="any", production_cpu=1, production_ram_mb=1024, staging_cpu=0.5, staging_ram_mb=512, storage_gb=5, price_monthly_cents=2000, price_annual_cents=18000)
        Subscription.objects.create(project=self.p, plan=self.plan, status="active", billing_period="monthly")
        self.env = Environment.objects.create(project=self.p, kind="production", branch="main", status="running")
        self.req = BackupAccessRequest.objects.create(project=self.p, requested_by=self.cust, message="Please open my backups")
        self.ticket = Ticket.objects.create(user=self.cust, subject="Help me", project=self.p)
        self.api = APIClient()
        self.api.force_authenticate(self.staff)

    def test_broadcast_audiences_levels_links_and_the_sent_log(self):
        from notifications.models import Broadcast, Notification
        bad = [{"title": "x", "audience": "nope"}, {"title": "x", "level": "huge"}, {"title": "x", "link": "javascript:alert(1)"}, {"title": ""}]
        for b in bad:
            self.assertEqual(self.api.post("/api/operator/notify/", b, format="json").status_code, 400, b)
        r = self.api.post("/api/operator/notify/", {"audience": "owners", "title": "Maintenance", "message": "10 min", "level": "warning", "link": "/help", "send_email": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["people"], r.json()["bells"], r.json()["emailed"]), (1, 1, 1))
        n = Notification.objects.get(title="Maintenance")
        self.assertEqual((n.severity, n.project_id), ("warning", self.p.id))
        self.assertIn("/help", n.message)
        self.assertEqual(Broadcast.objects.get().audience, "owners")
        self.assertEqual(self.api.get("/api/operator/notify/").json()["results"][0]["title"], "Maintenance")
        self.assertEqual(self.api.post("/api/operator/notify/", {"audience": "people", "emails": "nobody@example.com", "title": "x"}, format="json").status_code, 409)
        r = self.api.post("/api/operator/notify/", {"audience": "people", "emails": "other@example.com", "title": "Hi"}, format="json")
        self.assertEqual((r.json()["people"], r.json()["bells"]), (1, 0))  # no project: no bell, a log entry

    def test_backup_request_grant_and_decline(self):
        from environments.models import BackupGrant
        r = self.api.get("/api/operator/backup-requests/").json()["results"]
        self.assertEqual(r[0]["by"], "cust@example.com")
        self.assertEqual(self.api.post(f"/api/operator/backup-requests/{self.req.id}/reply/", {"action": "decline"}, format="json").status_code, 400)
        ok = self.api.post(f"/api/operator/backup-requests/{self.req.id}/reply/", {"action": "grant"}, format="json")
        self.assertEqual(ok.json()["status"], "granted")
        self.assertTrue(BackupGrant.objects.filter(project=self.p, user=self.cust, revoked=False).exists())
        self.assertEqual(self.api.post(f"/api/operator/backup-requests/{self.req.id}/reply/", {"action": "grant"}, format="json").status_code, 409)

    def test_invoices_create_list_filter_and_csv(self):
        bad = self.api.post("/api/operator/invoices/", {"customer": "nobody@example.com", "title": "T", "lines": [{"description": "a", "quantity": 1, "unit_price": 5}]}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.api.post("/api/operator/invoices/", {"customer": "cust@example.com", "title": "Setup", "lines": [{"description": "Day", "quantity": 2, "unit_price": "150.50"}, {"description": "", "quantity": 1, "unit_price": 1}]}, format="json").status_code, 400)
        r = self.api.post("/api/operator/invoices/", {"customer": "cust@example.com", "title": "Setup", "lines": [{"description": "Day", "quantity": 2, "unit_price": "150.50"}]}, format="json")
        self.assertEqual((r.status_code, r.json()["amount_cents"]), (201, 30100))
        rows = self.api.get("/api/operator/invoices/").json()["results"]
        self.assertEqual((rows[0]["kind"], rows[0]["customer"]), ("custom", "cust@example.com"))
        self.assertEqual(self.api.get("/api/operator/invoices/?status=paid").json()["results"], [])
        csv_text = self.api.get("/api/operator/invoices/export/").content.decode()
        self.assertIn("cust@example.com", csv_text)
        self.assertIn("301.00", csv_text)

    def test_infrastructure_regions_and_series(self):
        from infrastructure.models import CloudProviderAccount, DeploymentRegion
        acct = CloudProviderAccount.objects.create(name="hz", provider="hetzner")
        DeploymentRegion.objects.create(code="eu", label="Europe", provider_account=acct, is_active=True)
        d = self.api.get("/api/operator/infrastructure/?range=6h").json()
        self.assertEqual((d["range"], d["regions"][0]["label"], d["regions"][0]["problem"]), ("6h", "Europe", ""))
        self.assertEqual(d["cloud_accounts"][0]["name"], "hz")

    def test_support_inbox_reply_and_close(self):
        d = self.api.get("/api/operator/tickets/").json()["results"]
        self.assertEqual(d[0]["subject"], "Help me")
        self.assertEqual(self.api.post(f"/api/operator/tickets/{self.ticket.id}/reply/", {"body": ""}, format="json").status_code, 400)
        r = self.api.post(f"/api/operator/tickets/{self.ticket.id}/reply/", {"body": "On it", "close": False}, format="json")
        self.assertEqual(r.json()["status"], "answered")
        detail = self.api.get(f"/api/operator/tickets/{self.ticket.id}/").json()
        self.assertEqual((detail["messages"][-1]["from_staff"], detail["messages"][-1]["body"]), (True, "On it"))
        self.assertEqual(self.api.post(f"/api/operator/tickets/{self.ticket.id}/reply/", {"body": "Done", "close": True}, format="json").json()["status"], "closed")

    def test_customers_cannot_reach_any_of_it(self):
        self.api.force_authenticate(self.cust)
        for path in ("notify", "backup-requests", "invoices", "invoices/export", "infrastructure", "tickets"):
            self.assertEqual(self.api.get(f"/api/operator/{path}/").status_code, 403, path)


class OperatorOddsTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create_user("staff@example.com", "password12345", is_staff=True)
        self.cust = U.objects.create_user("cust@example.com", "password12345")
        self.ws = Workspace.objects.create(name="Acme", owner=self.cust)
        self.node = Project.objects.create(workspace=self.ws, name="web", stack="node", stack_version="20")
        self.odoo = Project.objects.create(workspace=self.ws, name="erp", stack="odoo", stack_version="17")
        self.api = APIClient()
        self.api.force_authenticate(self.staff)

    def test_test_email_reports_honestly(self):
        r = self.api.post("/api/operator/test-email/")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["sent"])  # no provider in tests: printed to the log
        self.assertIn("Email configuration", r.json()["message"])

    def test_version_override_not_for_odoo(self):
        from branding.models import StackConfig
        StackConfig.objects.update_or_create(stack="node", defaults={"label": "Node", "versions": ["22", "20"]})
        self.assertEqual(self.api.post(f"/api/operator/projects/{self.odoo.id}/version/", {"stack_version": "19"}, format="json").status_code, 409)
        self.assertEqual(self.api.post(f"/api/operator/projects/{self.node.id}/version/", {"stack_version": "99"}, format="json").status_code, 400)
        self.assertEqual(self.api.post(f"/api/operator/projects/{self.node.id}/version/", {"stack_version": "22"}, format="json").status_code, 200)
        self.node.refresh_from_db()
        self.assertEqual(self.node.stack_version, "22")

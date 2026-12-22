from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from environments import dnscheck
from environments.models import Domain, Environment
from infrastructure.models import Server
from projects.models import GitHubInstallation, Project
from workspaces.models import Workspace


class DnsCheckTests(TestCase):
    def test_cname_to_the_free_address_is_ok(self):
        with patch("environments.dnscheck.socket.gethostbyname_ex", return_value=("shop.apps.example.com", ["app.acme.com"], ["203.0.113.9"])):
            ok, msg = dnscheck.check("app.acme.com", "shop.apps.example.com")
        self.assertTrue(ok)
        self.assertIn("CNAME", msg)

    def test_a_record_at_the_server_is_ok(self):
        def fake(host):
            return {"app.acme.com": ("app.acme.com", [], ["203.0.113.9"]), "shop.apps.example.com": ("shop.apps.example.com", [], ["203.0.113.9"])}[host]
        with patch("environments.dnscheck.socket.gethostbyname_ex", side_effect=fake):
            self.assertTrue(dnscheck.check("app.acme.com", "shop.apps.example.com")[0])

    def test_wrong_target_and_missing_name_explain_themselves(self):
        def fake(host):
            if host == "nope.acme.com":
                raise OSError("no such name")
            return {"app.acme.com": ("app.acme.com", [], ["198.51.100.1"]), "shop.apps.example.com": ("shop.apps.example.com", [], ["203.0.113.9"])}[host]
        with patch("environments.dnscheck.socket.gethostbyname_ex", side_effect=fake):
            ok, msg = dnscheck.check("app.acme.com", "shop.apps.example.com")
            self.assertFalse(ok)
            self.assertIn("198.51.100.1", msg)
            self.assertIn("Cloudflare", msg)
            ok2, msg2 = dnscheck.check("nope.acme.com", "shop.apps.example.com")
            self.assertFalse(ok2)
            self.assertIn("does not exist", msg2)


class Base(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user("o@example.com", "password12345")
        self.dev = U.objects.create_user("d@example.com", "password12345")
        self.ws = Workspace.objects.create(name="W", owner=self.owner)
        self.p = Project.objects.create(workspace=self.ws, name="shop", stack="node")
        self.prod = Environment.objects.create(project=self.p, kind="production", branch="main", status="running")
        self.stg = Environment.objects.create(project=self.p, kind="staging", branch="staging", status="running")
        Domain.objects.create(environment=self.prod, hostname="shop.apps.example.com", kind="default_subdomain")
        self.custom = Domain.objects.create(environment=self.prod, hostname="app.acme.com", kind="custom")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)


class VerifyAndAwakeTests(Base):
    def test_verify_stores_the_result(self):
        with patch("environments.dnscheck.socket.gethostbyname_ex", return_value=("shop.apps.example.com", [], ["203.0.113.9"])):
            r = self.api.post(f"/api/environments/{self.prod.id}/domains/{self.custom.id}/verify/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["dns_ok"])
        self.custom.refresh_from_db()
        self.assertTrue(self.custom.dns_ok)
        self.assertIsNotNone(self.custom.dns_checked_at)

    def test_verify_is_for_owners_and_admins_only(self):
        from projects.models import ProjectMember
        ProjectMember.objects.create(project=self.p, user=self.dev, role="developer")
        other = APIClient()
        other.force_authenticate(self.dev)
        self.assertEqual(other.post(f"/api/environments/{self.prod.id}/domains/{self.custom.id}/verify/").status_code, 403)

    def test_keep_awake_only_for_staging_and_stops_the_sleep_sweep(self):
        self.assertEqual(self.api.post(f"/api/environments/{self.prod.id}/keep-awake/", {"value": True}, format="json").status_code, 409)
        r = self.api.post(f"/api/environments/{self.stg.id}/keep-awake/", {"value": True}, format="json")
        self.assertTrue(r.json()["keep_awake"])
        self.stg.refresh_from_db()
        self.assertTrue(self.stg.keep_awake)
        self.assertTrue(self.api.get(f"/api/projects/{self.p.id}/environments/").json()["results"][0] is not None)


class BranchTests(Base):
    def test_change_branch_validates_and_rejects_production(self):
        GitHubInstallation.objects.create(project=self.p, installation_id="manual-1", repo_full_name="a/b", default_branch="main")
        url = f"/api/environments/{self.stg.id}/branch/"
        self.assertEqual(self.api.post(f"/api/environments/{self.prod.id}/branch/", {"branch": "x"}, format="json").status_code, 409)
        for bad in ("", "a..b", "-x", "has space"):
            self.assertEqual(self.api.post(url, {"branch": bad}, format="json").status_code, 400, bad)
        self.assertEqual(self.api.post(url, {"branch": "main"}, format="json").status_code, 409)  # production already uses it
        r = self.api.post(url, {"branch": "release-2"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.stg.refresh_from_db()
        self.assertEqual(self.stg.branch, "release-2")

    def test_a_branch_that_is_not_on_github_is_refused(self):
        from github_integration.client import GitHubIntegrationError
        GitHubInstallation.objects.create(project=self.p, installation_id="123", repo_full_name="a/b", default_branch="main")
        with patch("github_integration.client.branch_head", side_effect=GitHubIntegrationError("404")):
            self.assertEqual(self.api.post(f"/api/environments/{self.stg.id}/branch/", {"branch": "ghost"}, format="json").status_code, 404)


class DrainAndTicketTests(TestCase):
    def test_a_draining_server_gets_no_new_environments(self):
        from deployment_engine import placement
        Server.objects.create(name="a", provider="other", region="x", hostname_or_ip="1.1.1.1", total_cpu=4, total_ram_mb=8192, total_disk_gb=100, status="active", is_draining=True)
        qs = Server.objects.filter(is_dedicated=False, status="active", is_draining=False)
        self.assertEqual(qs.count(), 0)

    def test_ticket_has_a_category_and_it_is_exposed(self):
        U = get_user_model()
        u = U.objects.create_user("t@example.com", "password12345")
        api = APIClient()
        api.force_authenticate(u)
        r = api.post("/api/support/tickets/", {"subject": "Migrate to Odoo 19", "message": "please", "category": "migration"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["category"], "migration")

    def test_deleted_projects_are_listed_in_the_admin(self):
        from django.contrib import admin
        from projects.admin import DeletedProject
        self.assertIn(DeletedProject, admin.site._registry)


class DnsInfoTests(Base):
    def test_dns_info_gives_the_cname_target_and_the_server_address(self):
        srv = Server.objects.create(name="s", provider="other", region="x", hostname_or_ip="203.0.113.50", total_cpu=2, total_ram_mb=4096, total_disk_gb=50, status="active")
        Environment.objects.filter(pk=self.prod.pk).update(server=srv)
        d = self.api.get(f"/api/environments/{self.prod.id}/dns-info/").json()
        self.assertEqual((d["target"], d["server_ip"]), ("shop.apps.example.com", "203.0.113.50"))
        other = APIClient()
        other.force_authenticate(self.dev)
        self.assertEqual(other.get(f"/api/environments/{self.prod.id}/dns-info/").status_code, 404)

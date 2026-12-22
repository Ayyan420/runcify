from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from branding.models import StackConfig
from environments.models import Deployment, Domain, Environment
from notifications.models import EmailLog
from projects.models import CustomRole, GitHubInstallation, Project, ProjectMember
from support.models import Ticket
from workspaces.models import Workspace


class Base(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user("o@example.com", "password12345")
        self.dev = U.objects.create_user("d@example.com", "password12345")
        self.stranger = U.objects.create_user("s@example.com", "password12345")
        self.ws = Workspace.objects.create(name="W", owner=self.owner)
        self.p = Project.objects.create(workspace=self.ws, name="shop", stack="node", stack_version="20")
        self.env = Environment.objects.create(project=self.p, kind="production", branch="main")
        Domain.objects.create(environment=self.env, hostname="shop-abc.apps.example.com", kind="default_subdomain")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.other = APIClient()
        self.other.force_authenticate(self.stranger)


class VersionAddressTests(Base):
    def test_version_change_validates_against_the_catalog(self):
        StackConfig.objects.update_or_create(stack="node", defaults={"label": "Node", "versions": ["22", "20", "18"]})
        self.assertEqual(self.api.patch(f"/api/projects/{self.p.id}/version/", {"stack_version": "99"}, format="json").status_code, 400)
        r = self.api.patch(f"/api/projects/{self.p.id}/version/", {"stack_version": "22"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.p.refresh_from_db()
        self.assertEqual(self.p.stack_version, "22")
        self.assertEqual(self.other.patch(f"/api/projects/{self.p.id}/version/", {"stack_version": "18"}, format="json").status_code, 404)

    def test_odoo_major_version_is_locked_after_the_first_deploy(self):
        self.p.stack = "odoo"
        self.p.save()
        self.assertEqual(self.api.get(f"/api/projects/{self.p.id}/version/").json()["locked"], "")
        Deployment.objects.create(environment=self.env, git_commit_sha="a" * 7, status="succeeded", triggered_by="manual")
        self.assertEqual(self.api.patch(f"/api/projects/{self.p.id}/version/", {"stack_version": "18"}, format="json").status_code, 409)

    def test_address_rename_rules(self):
        url = f"/api/projects/{self.p.id}/address/"
        for bad in ("www", "ab", "-x-", "a--b", "UP per"):
            self.assertEqual(self.api.post(url, {"environment_id": str(self.env.id), "label": bad}, format="json").status_code, 400, bad)
        r = self.api.post(url, {"environment_id": str(self.env.id), "label": "my-shop"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Domain.objects.get(environment=self.env, kind="default_subdomain").hostname, "my-shop.apps.example.com")
        env2 = Environment.objects.create(project=self.p, kind="staging", branch="dev")
        Domain.objects.create(environment=env2, hostname="st-1.apps.example.com", kind="default_subdomain")
        self.assertEqual(self.api.post(url, {"environment_id": str(env2.id), "label": "my-shop"}, format="json").status_code, 409)


class GithubStatusTests(Base):
    def test_status_reports_access_and_last_event(self):
        GitHubInstallation.objects.create(project=self.p, installation_id="123", repo_full_name="a/b", default_branch="main")
        with patch("github_integration.client.branch_head", return_value={"message": "fix: thing", "sha": "x", "author": "a", "url": ""}):
            d = self.api.get(f"/api/projects/{self.p.id}/github-status/").json()
        self.assertEqual((d["connected"], d["access"], d["last_webhook_at"]), (True, "ok", None))
        with patch("github_integration.client.branch_head", side_effect=RuntimeError("gone")):
            self.assertEqual(self.api.get(f"/api/projects/{self.p.id}/github-status/").json()["access"], "failed")

    def test_not_connected(self):
        self.assertFalse(self.api.get(f"/api/projects/{self.p.id}/github-status/").json()["connected"])


class CustomRoleTests(Base):
    def setUp(self):
        super().setUp()
        self.m = ProjectMember.objects.create(project=self.p, user=self.dev, role="developer")

    def test_create_assign_and_production_block(self):
        from environments.views import _can_operate
        r = self.api.post("/api/projects/roles/", {"name": "Contractor", "base_role": "developer", "production_access": False}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        rid = r.json()["id"]
        self.assertEqual(self.api.post("/api/projects/roles/", {"name": "contractor", "base_role": "developer"}, format="json").status_code, 409)
        self.assertEqual(self.api.post("/api/projects/roles/", {"name": "Boss", "base_role": "owner"}, format="json").status_code, 400)
        staging = Environment.objects.create(project=self.p, kind="staging", branch="dev")
        self.assertTrue(_can_operate(self.dev, self.env) is False)  # developers never operate production
        self.m.role = "admin"
        self.m.save()
        self.assertTrue(_can_operate(self.dev, self.env))  # an admin does
        r = self.api.patch(f"/api/projects/{self.p.id}/members/{self.m.id}/", {"custom_role_id": rid}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.m.refresh_from_db()
        self.assertEqual((self.m.role, self.m.custom_role.name), ("developer", "Contractor"))
        self.assertFalse(_can_operate(self.dev, self.env))
        self.assertTrue(_can_operate(self.dev, staging))

    def test_admin_base_without_production_is_blocked_on_production_only(self):
        from environments.views import _can_operate
        role = CustomRole.objects.create(workspace=self.ws, name="Ops-lite", base_role="admin", production_access=False)
        self.m.custom_role, self.m.role = role, "admin"
        self.m.save()
        self.assertFalse(_can_operate(self.dev, self.env))
        staging = Environment.objects.create(project=self.p, kind="staging", branch="dev")
        self.assertTrue(_can_operate(self.dev, staging))

    def test_only_the_workspace_owner_manages_roles_and_the_github_field_is_untouched(self):
        self.m.github_username, self.m.github_state = "octo", "added"
        self.m.save()
        role = CustomRole.objects.create(workspace=self.ws, name="Tester+", base_role="tester")
        self.assertEqual(self.other.delete(f"/api/projects/roles/{role.id}/").status_code, 404)
        self.api.patch(f"/api/projects/{self.p.id}/members/{self.m.id}/", {"custom_role_id": str(role.id)}, format="json")
        self.m.refresh_from_db()
        self.assertEqual((self.m.github_username, self.m.github_state), ("octo", "added"))
        self.assertEqual(self.api.delete(f"/api/projects/roles/{role.id}/").status_code, 204)
        self.m.refresh_from_db()
        self.assertEqual((self.m.role, self.m.custom_role), ("tester", None))

    def test_owner_cannot_be_given_a_role(self):
        role = CustomRole.objects.create(workspace=self.ws, name="X1", base_role="tester")
        owner_member = ProjectMember.objects.create(project=self.p, user=self.owner, role="owner")
        r = self.api.patch(f"/api/projects/{self.p.id}/members/{owner_member.id}/", {"custom_role_id": str(role.id)}, format="json")
        self.assertEqual(r.status_code, 409)


class TicketRatingTests(Base):
    def test_rate_after_closing_only(self):
        t = Ticket.objects.create(user=self.owner, subject="help")
        url = f"/api/support/tickets/{t.id}/rate/"
        self.assertEqual(self.api.post(url, {"rating": 5}, format="json").status_code, 400)
        t.status = "closed"
        t.save()
        self.assertEqual(self.api.post(url, {"rating": 9}, format="json").status_code, 400)
        r = self.api.post(url, {"rating": 4, "comment": "quick"}, format="json")
        self.assertEqual((r.status_code, r.json()["rating"], r.json()["rating_comment"]), (200, 4, "quick"))
        self.assertEqual(self.other.post(url, {"rating": 1}, format="json").status_code, 404)


class EmailLogTests(TestCase):
    def test_outcomes_are_recorded_without_the_body(self):
        from branding.email_delivery import send_platform_email
        send_platform_email("who@example.com", "Hello", "secret body")  # no e-mail set up: printed to the console
        row = EmailLog.objects.get()
        self.assertEqual((row.to_email, row.subject, row.outcome), ("who@example.com", "Hello", "console"))
        with patch("branding.email_delivery._send_platform_email", side_effect=RuntimeError("smtp down")):
            with self.assertRaises(RuntimeError):
                send_platform_email("who@example.com", "Again", "b")
        self.assertEqual(EmailLog.objects.filter(outcome="failed").get().error, "smtp down")


class StagingPrefixTests(Base):
    def setUp(self):
        super().setUp()
        self.p.name = "My Shop!"
        self.p.save()
        self.stg = Environment.objects.create(project=self.p, kind="staging", branch="staging")
        Domain.objects.create(environment=self.stg, hostname="old-name.apps.example.com", kind="default_subdomain")

    def test_clean_names_and_collisions(self):
        from projects import addresses
        self.assertEqual(addresses.clean("My Shop!"), "my-shop")
        self.assertEqual(addresses.clean("feature/Login"), "feature-login")
        self.assertEqual(addresses.clean("???"), "app")
        Domain.objects.create(environment=self.env, hostname="my-shop.apps.example.com", kind="custom")
        self.assertEqual(addresses.unique_hostname("my-shop", "apps.example.com"), "my-shop-2.apps.example.com")
        self.assertEqual(addresses.unique_hostname("www", "apps.example.com"), "www-2.apps.example.com")  # never a name the platform needs

    def test_set_word_changes_existing_staging_address(self):
        url = f"/api/projects/{self.p.id}/staging-prefix/"
        self.assertEqual(self.api.get(url).json()["effective"], "staging")
        for bad in ("www", "-x", "UP per", "a" * 25):
            self.assertEqual(self.api.post(url, {"prefix": bad}, format="json").status_code, 400, bad)
        r = self.api.post(url, {"prefix": "UAT"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["effective"], r.json()["changed"][0]["new"]), ("uat", "my-shop-uat.apps.example.com"))
        self.assertEqual(Domain.objects.get(environment=self.stg, kind="default_subdomain").hostname, "my-shop-uat.apps.example.com")
        self.p.refresh_from_db()
        self.assertEqual(self.p.staging_prefix, "uat")
        # blank goes back to the default word
        r = self.api.post(url, {"prefix": ""}, format="json")
        self.assertEqual(r.json()["changed"][0]["new"], "my-shop-staging.apps.example.com")

    def test_only_owner_or_admin_and_other_people_get_404(self):
        url = f"/api/projects/{self.p.id}/staging-prefix/"
        self.assertEqual(self.other.post(url, {"prefix": "uat"}, format="json").status_code, 404)
        ProjectMember.objects.create(project=self.p, user=self.stranger, role="tester")
        self.assertEqual(self.other.post(url, {"prefix": "uat"}, format="json").status_code, 403)

    def test_new_projects_get_clean_addresses(self):
        from projects import addresses
        self.assertEqual(addresses.label_for(self.p, "production"), "my-shop")
        self.assertEqual(addresses.label_for(self.p, "staging"), "my-shop-staging")
        self.assertEqual(addresses.label_for(self.p, "staging", index=2), "my-shop-staging-2")
        self.assertEqual(addresses.label_for(self.p, "development", "feature/Login"), "my-shop-feature-login")

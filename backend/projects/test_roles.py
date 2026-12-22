from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from environments.models import Environment
from environments.views import _can_operate
from projects import roles
from projects.models import Project, ProjectMember
from workspaces.models import Workspace


class RoleRuleTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user("o@example.com", "password12345")
        self.people = {r: U.objects.create_user(f"{r}@example.com", "password12345") for r in ("manager", "admin", "developer", "tester", "billing_viewer", "viewer")}
        self.ws = Workspace.objects.create(name="W", owner=self.owner)
        self.p = Project.objects.create(workspace=self.ws, name="shop", stack="node")
        ProjectMember.objects.create(project=self.p, user=self.owner, role="owner")
        for r, u in self.people.items():
            ProjectMember.objects.create(project=self.p, user=u, role=r)
        self.prod = Environment.objects.create(project=self.p, kind="production", branch="main", status="running")
        self.stg = Environment.objects.create(project=self.p, kind="staging", branch="staging", status="running")

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_who_can_operate_what(self):
        expect = {"manager": (True, True), "admin": (True, True), "developer": (False, True), "tester": (False, False), "billing_viewer": (False, False), "viewer": (False, False)}
        for role, (prod, stg) in expect.items():
            self.assertEqual(_can_operate(self.people[role], self.prod), prod, f"{role} production")
            self.assertEqual(_can_operate(self.people[role], self.stg), stg, f"{role} staging")

    def test_only_the_owner_makes_a_manager(self):
        body = {"email": "new@example.com", "role": "manager"}
        self.assertEqual(self.api(self.people["admin"]).post(f"/api/projects/{self.p.id}/invitations/", body, format="json").status_code, 403)
        self.assertEqual(self.api(self.people["manager"]).post(f"/api/projects/{self.p.id}/invitations/", body, format="json").status_code, 403)
        self.assertEqual(self.api(self.owner).post(f"/api/projects/{self.p.id}/invitations/", body, format="json").status_code, 201)
        # a manager may invite people below Manager
        ok = self.api(self.people["manager"]).post(f"/api/projects/{self.p.id}/invitations/", {"email": "dev2@example.com", "role": "developer"}, format="json")
        self.assertEqual(ok.status_code, 201, ok.content)

    def test_testers_and_viewers_cannot_invite(self):
        for r in ("tester", "viewer", "billing_viewer", "developer"):
            self.assertEqual(self.api(self.people[r]).post(f"/api/projects/{self.p.id}/invitations/", {"email": "x@example.com", "role": "tester"}, format="json").status_code, 403, r)

    def test_repository_and_enterprise_settings_are_owner_only(self):
        from infrastructure.models import EnterpriseSource
        EnterpriseSource.objects.update_or_create(pk=1, defaults={"mode": "both"})
        self.p.edition = "enterprise"
        self.p.save()
        body = {"enterprise_repo": "me/ee", "enterprise_token": "t"}
        self.assertEqual(self.api(self.people["admin"]).patch(f"/api/projects/{self.p.id}/enterprise/", body, format="json").status_code, 403)
        self.assertEqual(self.api(self.people["manager"]).patch(f"/api/projects/{self.p.id}/enterprise/", body, format="json").status_code, 403)
        self.assertEqual(self.api(self.owner).patch(f"/api/projects/{self.p.id}/enterprise/", body, format="json").status_code, 200)

    def test_the_matrix_matches_the_lists_the_checks_use(self):
        m = roles.build()
        self.assertEqual([r["key"] for r in m["roles"]], ["owner", "manager", "admin", "developer", "tester", "billing_viewer", "viewer"])
        by = {c["label"]: c["roles"] for c in m["capabilities"]}
        self.assertEqual(by["Delete the project"], ["owner"])
        self.assertEqual(by["Restore or import a database into production"], list(roles.PRODUCTION_DATA_ROLES))
        self.assertEqual(by["Invite people and change roles"], list(roles.ADMIN_ROLES))
        self.assertIn("developer", by["Terminal on staging and development"])
        self.assertNotIn("developer", by["Terminal on production"])
        r = self.api(self.people["viewer"]).get("/api/projects/role-matrix/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["capabilities"][0]["label"], "Deploy, rebuild and redeploy production")

    def test_a_manager_is_told_things_an_admin_is_told(self):
        from notifications.utils import recipients
        from notifications.models import Notification
        n = Notification.objects.create(project=self.p, kind="deployment_failed", severity="warning", title="x")
        emails = {u.email for u in recipients(self.p, n.kind)}
        self.assertIn("manager@example.com", emails)
        self.assertNotIn("viewer@example.com", emails)

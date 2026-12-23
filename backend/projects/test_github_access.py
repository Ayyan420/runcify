from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from github_integration.client import GitHubIntegrationError, valid_username
from projects.models import GitHubInstallation, Project, ProjectInvitation, ProjectMember
from workspaces.models import Workspace

ADD = "projects.github_access.add_collaborator"
REMOVE = "projects.github_access.remove_collaborator"


class GithubCollaboratorTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user("owner@example.com", "password12345")
        self.dev = U.objects.create_user("dev@example.com", "password12345")
        self.tester = U.objects.create_user("t@example.com", "password12345")
        ws = Workspace.objects.create(name="W", owner=self.owner)
        self.project = Project.objects.create(workspace=ws, name="shop")
        ProjectMember.objects.create(project=self.project, user=self.owner, role="owner")
        GitHubInstallation.objects.create(project=self.project, installation_id="42", repo_full_name="acme/shop")

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def invite(self, user, role="developer", gh="octocat"):
        ProjectInvitation.objects.create(project=self.project, email=user.email, role=role, invited_by=self.owner, token=f"tok-{user.pk}",
                                         expires_at=timezone.now() + timezone.timedelta(days=1), github_username=gh)
        return self.api(user).post("/api/projects/invitations/accept/", {"token": f"tok-{user.pk}"}, format="json")

    def test_username_rules(self):
        for ok in ("octocat", "a", "a-b", "A1"):
            self.assertTrue(valid_username(ok), ok)
        for bad in ("", "-a", "a--b", "a b", "a/b", "x" * 40, "a;rm"):
            self.assertFalse(valid_username(bad), bad)

    def test_accepting_invites_to_github_with_push_for_developer(self):
        with patch(ADD, return_value="invited") as add:
            self.assertEqual(self.invite(self.dev).status_code, 200)
        add.assert_called_once_with(installation_id="42", repo_full_name="acme/shop", username="octocat", permission="push")
        m = ProjectMember.objects.get(user=self.dev)
        self.assertEqual((m.github_username, m.github_state), ("octocat", "invited"))

    def test_tester_gets_read_only(self):
        with patch(ADD, return_value="invited") as add:
            self.invite(self.tester, role="tester")
        self.assertEqual(add.call_args.kwargs["permission"], "pull")

    def test_github_failure_never_blocks_joining(self):
        with patch(ADD, side_effect=GitHubIntegrationError("nope")):
            self.assertEqual(self.invite(self.dev).status_code, 200)
        m = ProjectMember.objects.get(user=self.dev)
        self.assertEqual(m.github_state, "failed")

    def test_no_username_means_no_github_call(self):
        with patch(ADD) as add:
            self.invite(self.dev, gh="")
        add.assert_not_called()

    def test_project_without_repo_marks_failed_not_crash(self):
        GitHubInstallation.objects.all().delete()
        with patch(ADD) as add:
            self.invite(self.dev)
        add.assert_not_called()
        self.assertEqual(ProjectMember.objects.get(user=self.dev).github_state, "failed")

    def test_removing_a_member_removes_them_from_github(self):
        with patch(ADD, return_value="added"):
            self.invite(self.dev)
        m = ProjectMember.objects.get(user=self.dev)
        with patch(REMOVE, return_value="removed") as rem:
            r = self.api(self.owner).delete(f"/api/projects/{self.project.id}/members/{m.id}/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["github"], "removed")
        rem.assert_called_once()
        self.assertFalse(ProjectMember.objects.filter(pk=m.pk).exists())

    def test_removal_still_happens_when_github_fails(self):
        with patch(ADD, return_value="added"):
            self.invite(self.dev)
        m = ProjectMember.objects.get(user=self.dev)
        with patch(REMOVE, side_effect=GitHubIntegrationError("x")):
            r = self.api(self.owner).delete(f"/api/projects/{self.project.id}/members/{m.id}/")
        self.assertEqual(r.json()["github"], "failed")
        self.assertFalse(ProjectMember.objects.filter(pk=m.pk).exists())

    def test_only_owner_or_admin_can_remove_and_owner_is_protected(self):
        with patch(ADD, return_value="added"):
            self.invite(self.dev, role="developer")
            self.invite(self.tester, role="tester", gh="")
        t = ProjectMember.objects.get(user=self.tester)
        self.assertEqual(self.api(self.dev).delete(f"/api/projects/{self.project.id}/members/{t.id}/").status_code, 403)
        o = ProjectMember.objects.get(user=self.owner)
        self.assertEqual(self.api(self.owner).delete(f"/api/projects/{self.project.id}/members/{o.id}/").status_code, 409)

    def test_stranger_cannot_touch_members(self):
        stranger = get_user_model().objects.create_user("s@example.com", "password12345")
        o = ProjectMember.objects.get(user=self.owner)
        self.assertEqual(self.api(stranger).delete(f"/api/projects/{self.project.id}/members/{o.id}/").status_code, 404)

    def test_patch_changes_github_username(self):
        with patch(ADD, return_value="invited"):
            self.invite(self.dev)
        m = ProjectMember.objects.get(user=self.dev)
        with patch(ADD, return_value="invited") as add, patch(REMOVE, return_value="removed") as rem:
            r = self.api(self.owner).patch(f"/api/projects/{self.project.id}/members/{m.id}/", {"github_username": "@newname"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["github_username"], "newname")
        rem.assert_called_once()
        add.assert_called_once()
        bad = self.api(self.owner).patch(f"/api/projects/{self.project.id}/members/{m.id}/", {"github_username": "a b"}, format="json")
        self.assertEqual(bad.status_code, 400)


class InvitationPreviewTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        U = get_user_model()
        self.owner = U.objects.create_user("own@example.com", "password12345")
        self.project = Project.objects.create(workspace=Workspace.objects.create(name="W", owner=self.owner), name="Shop")
        self.inv = ProjectInvitation.objects.create(project=self.project, email="new@example.com", role="developer", invited_by=self.owner,
                                                    token="preview-token", expires_at=timezone.now() + timezone.timedelta(days=1))

    def test_preview_needs_no_login_and_says_what_it_is_for(self):
        r = APIClient().get("/api/projects/invitations/preview/?token=preview-token")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["project_name"], r.data["role_label"], r.data["has_account"], r.data["expired"]), ("Shop", "Developer", False, False))

    def test_unknown_token_is_404_and_expired_is_flagged(self):
        self.assertEqual(APIClient().get("/api/projects/invitations/preview/?token=nope").status_code, 404)
        self.assertEqual(APIClient().get("/api/projects/invitations/preview/").status_code, 404)
        ProjectInvitation.objects.filter(pk=self.inv.pk).update(expires_at=timezone.now() - timezone.timedelta(days=1))
        self.assertTrue(APIClient().get("/api/projects/invitations/preview/?token=preview-token").data["expired"])

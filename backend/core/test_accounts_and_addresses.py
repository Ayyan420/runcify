"""Deleting an account, the address in the sign-in log, and what we say when GitHub refuses."""
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from accounts.mfa import login_as_verified_staff
from core.ip import client_ip_from_headers
from core.otp import OTP_MAX_ATTEMPTS, generate_otp, verify_otp
from core.test_eusol_gaps import Base
from github_integration.client import _why_refused
from projects.models import ProjectInvitation
from workspaces.models import Workspace

User = get_user_model()


class DeleteUserTests(Base):
    def url(self, user):
        return f"/api/operator/users/{user.id}/delete/"

    def test_only_an_account_that_leaves_nothing_behind(self):
        for user in (self.owner, self.staff):
            self.assertTrue(self.boss.get(self.url(user)).json()["blockers"])
            self.assertEqual(self.boss.post(self.url(user), {"email": user.email}, format="json").status_code, 409)
        self.project.soft_delete()
        self.assertIn("payment records", " ".join(self.boss.get(self.url(self.owner)).json()["blockers"]))
        new = User.objects.create_user("new@example.com", "password12345")
        Workspace.objects.create(name="N", owner=new)
        invite = ProjectInvitation.objects.create(project=self.project, email="x@example.com", role="viewer", invited_by=new, expires_at=self.project.created_at)
        self.assertEqual(self.api.post(self.url(new), {"email": new.email}, format="json").status_code, 403)
        self.assertEqual(self.boss.post(self.url(new), {"email": "wrong"}, format="json").status_code, 400)
        self.assertEqual(self.boss.post(self.url(new), {"email": new.email}, format="json").json(), {"deleted": True})
        self.assertFalse(User.objects.filter(email="new@example.com").exists())
        invite.refresh_from_db()
        self.assertEqual(invite.invited_by, self.owner)

    def test_the_admin_panel_does_not_delete_a_project_that_is_still_running(self):
        login_as_verified_staff(self.client, self.staff)
        self.assertEqual(self.client.get(f"/admin/projects/project/{self.project.id}/change/").status_code, 200)
        self.assertEqual(self.client.post(f"/admin/projects/project/{self.project.id}/delete/", {"post": "yes"}).status_code, 403)
        self.assertTrue(type(self.project).objects.filter(pk=self.project.pk).exists())


class AddressTests(SimpleTestCase):
    def test_a_visitor_cannot_choose_the_address_in_the_log(self):
        sent = {"CF-Connecting-IP": "1.1.1.1", "True-Client-IP": "1.1.1.1", "X-Forwarded-For": "1.1.1.1, 203.0.113.9"}
        self.assertEqual(client_ip_from_headers(sent), "203.0.113.9")
        self.assertEqual(client_ip_from_headers({**sent, "X-Real-IP": "203.0.113.8"}), "203.0.113.8")
        self.assertEqual(client_ip_from_headers({}, "10.0.0.1"), "10.0.0.1")
        with override_settings(BEHIND_CLOUDFLARE=True):
            self.assertEqual(client_ip_from_headers({**sent, "X-Real-IP": "203.0.113.8"}), "1.1.1.1")

    def test_a_code_dies_after_too_many_guesses(self):
        cache.clear()
        code = generate_otp("t", "a")
        for _ in range(OTP_MAX_ATTEMPTS - 1):
            self.assertFalse(verify_otp("t", "a", "x"))
        self.assertTrue(verify_otp("t", "a", code))
        self.assertFalse(verify_otp("t", "a", code))  # used once
        code = generate_otp("t", "a")
        for _ in range(OTP_MAX_ATTEMPTS):
            verify_otp("t", "a", "x")
        self.assertFalse(verify_otp("t", "a", code))

    def test_when_github_refuses_we_say_what_to_do(self):
        why = lambda code, text, **headers: _why_refused(SimpleNamespace(status_code=code, text=text, headers=headers))  # noqa: E731
        self.assertIn("Try again later", why(403, "API rate limit exceeded"))
        self.assertIn("suspended", why(403, "This installation has been suspended"))
        self.assertIn("permission", why(403, "Resource not accessible by integration"))
        self.assertIn("Connect GitHub again", why(401, "Bad credentials"))
        self.assertEqual(why(404, "Not Found"), "")

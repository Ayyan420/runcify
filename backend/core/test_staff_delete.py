from django.contrib.auth import get_user_model
from unittest.mock import patch
from django.test import TestCase
from rest_framework.test import APIClient

from core.otp import generate_otp
from projects.models import Project
from workspaces.models import Workspace

U = get_user_model()


class StaffDeleteTests(TestCase):
    def setUp(self):
        self.owner = U.objects.create_user("cust@example.com", "password12345")
        self.project = Project.objects.create(workspace=Workspace.objects.create(name="W", owner=self.owner), name="Shop")
        self.su = U.objects.create_user("su@example.com", "password12345", is_staff=True, is_superuser=True)
        self.staff = U.objects.create_user("st@example.com", "password12345", is_staff=True)
        self.c = APIClient()
        self.c.force_authenticate(self.su)
        self.base = f"/api/operator/projects/{self.project.id}/delete/"

    def test_code_goes_to_the_staff_member_not_the_customer(self):
        with patch("branding.email_delivery.send_platform_email") as send:
            self.assertEqual(self.c.post(self.base + "request/").status_code, 200)
        self.assertEqual(send.call_args.args[0], "su@example.com")

    def test_needs_name_code_and_reason(self):
        code = generate_otp("staff_project_delete", f"{self.project.id}:{self.su.id}")
        ok = {"project_name": "Shop", "code": code, "reason": "abuse report"}
        for bad in ({**ok, "reason": "x"}, {**ok, "project_name": "shop2"}, {**ok, "code": "000000"}):
            self.assertEqual(self.c.post(self.base, bad, format="json").status_code, 400, bad)
        self.project.refresh_from_db()
        self.assertIsNone(self.project.deleted_at)
        with patch("branding.email_delivery.send_platform_email") as send:
            self.assertEqual(self.c.post(self.base, ok, format="json").status_code, 200)
        self.assertFalse(Project.objects.alive().filter(pk=self.project.pk).exists())
        self.assertEqual(send.call_args.args[0], "cust@example.com")
        self.assertIn("abuse report", send.call_args.args[2])

    def test_a_code_for_one_staff_member_does_not_work_for_another_and_non_superusers_are_refused(self):
        code = generate_otp("staff_project_delete", f"{self.project.id}:{self.su.id}")
        other = APIClient()
        other.force_authenticate(self.staff)
        self.assertEqual(other.post(self.base + "request/").status_code, 403)
        self.assertEqual(other.post(self.base, {"project_name": "Shop", "code": code, "reason": "because"}, format="json").status_code, 403)

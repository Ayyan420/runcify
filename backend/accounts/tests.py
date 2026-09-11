from urllib.parse import urlparse

from django.core.cache import cache
from django.test import TestCase

from accounts.models import User
from audit.models import AuditEvent
from core.otp import generate_otp


class EmailOTPLoginTests(TestCase):
    def tearDown(self):
        cache.clear()

    def test_request_otp_always_returns_sent(self):
        res = self.client.post("/api/auth/email-otp/request/", {"email": "new@example.com"}, content_type="application/json")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["sent"])

    def test_verify_creates_user_and_workspace_on_first_login(self):
        self.client.post("/api/auth/email-otp/request/", {"email": "new@example.com"}, content_type="application/json")
        code = cache.get("otp:email_login:new@example.com:code")
        self.assertIsNotNone(code)

        res = self.client.post(
            "/api/auth/email-otp/verify/",
            {"email": "new@example.com", "code": code},
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIn("access", body)
        self.assertIn("refresh", body)

        user = User.objects.get(email="new@example.com")
        self.assertIsNotNone(user.email_verified_at)
        self.assertTrue(user.owned_workspaces.exists())

    def test_verify_rejects_wrong_code(self):
        generate_otp("email_login", "someone@example.com")
        res = self.client.post(
            "/api/auth/email-otp/verify/",
            {"email": "someone@example.com", "code": "000000"},
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_code")

    def test_verify_rejects_reused_code(self):
        code = generate_otp("email_login", "reuse@example.com")
        first = self.client.post(
            "/api/auth/email-otp/verify/",
            {"email": "reuse@example.com", "code": code},
            content_type="application/json",
        )
        self.assertEqual(first.status_code, 200)

        second = self.client.post(
            "/api/auth/email-otp/verify/",
            {"email": "reuse@example.com", "code": code},
            content_type="application/json",
        )
        self.assertEqual(second.status_code, 400)

    def test_login_does_not_recreate_workspace(self):
        self.client.post("/api/auth/email-otp/request/", {"email": "returning@example.com"}, content_type="application/json")
        code = cache.get("otp:email_login:returning@example.com:code")
        self.client.post(
            "/api/auth/email-otp/verify/",
            {"email": "returning@example.com", "code": code},
            content_type="application/json",
        )

        self.client.post("/api/auth/email-otp/request/", {"email": "returning@example.com"}, content_type="application/json")
        code2 = cache.get("otp:email_login:returning@example.com:code")
        self.client.post(
            "/api/auth/email-otp/verify/",
            {"email": "returning@example.com", "code": code2},
            content_type="application/json",
        )

        user = User.objects.get(email="returning@example.com")
        self.assertEqual(user.owned_workspaces.count(), 1)


class ImpersonationTests(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_superuser(email="root@runcify.local", password="rootpass123")
        self.staff = User.objects.create_user(email="staffer@runcify.local", password="staffpass123", is_staff=True)
        self.customer = User.objects.create_user(email="customer@example.com", password="custpass123")

    def _extract_code(self, response):
        self.assertEqual(response.status_code, 302)
        path = urlparse(response.url).path
        return path.rstrip("/").split("/")[-1]

    def test_non_superuser_cannot_start_impersonation(self):
        self.client.force_login(self.staff)
        res = self.client.get(f"/admin/accounts/user/{self.customer.pk}/impersonate/")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/admin/accounts/user/", res.url)
        self.assertFalse(AuditEvent.objects.filter(action="user.impersonation_started").exists())

    def test_cannot_impersonate_staff_or_superuser(self):
        self.client.force_login(self.superuser)
        res = self.client.get(f"/admin/accounts/user/{self.staff.pk}/impersonate/")
        self.assertEqual(res.status_code, 302)
        self.assertFalse(AuditEvent.objects.filter(action="user.impersonation_started").exists())

    def test_superuser_can_impersonate_and_exchange_for_real_jwt(self):
        self.client.force_login(self.superuser)
        start = self.client.get(f"/admin/accounts/user/{self.customer.pk}/impersonate/")
        code = self._extract_code(start)
        self.assertTrue(
            AuditEvent.objects.filter(action="user.impersonation_started", target_id=str(self.customer.pk)).exists()
        )

        exchange = self.client.post(
            "/api/auth/impersonate/exchange/", {"code": code}, content_type="application/json"
        )
        self.assertEqual(exchange.status_code, 200)
        body = exchange.json()
        self.assertIn("access", body)
        self.assertIn("refresh", body)
        self.assertTrue(
            AuditEvent.objects.filter(action="user.impersonation_exchanged", target_id=str(self.customer.pk)).exists()
        )

    def test_exchange_code_is_single_use(self):
        self.client.force_login(self.superuser)
        start = self.client.get(f"/admin/accounts/user/{self.customer.pk}/impersonate/")
        code = self._extract_code(start)

        first = self.client.post("/api/auth/impersonate/exchange/", {"code": code}, content_type="application/json")
        self.assertEqual(first.status_code, 200)

        second = self.client.post("/api/auth/impersonate/exchange/", {"code": code}, content_type="application/json")
        self.assertEqual(second.status_code, 400)

    def test_exchange_rejects_invalid_code(self):
        res = self.client.post(
            "/api/auth/impersonate/exchange/", {"code": "not-a-real-code"}, content_type="application/json"
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_code")

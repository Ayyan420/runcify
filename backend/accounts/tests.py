from django.core.cache import cache
from django.test import TestCase

from accounts.models import User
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

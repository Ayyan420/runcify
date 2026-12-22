import pyotp
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from core.otp import generate_otp


class TwoFactorTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(email="u@example.com", password="Sup3r-secret-pw")
        self.client = APIClient()

    def _login(self, **extra):
        return self.client.post("/api/auth/login/", {"email": "u@example.com", "password": "Sup3r-secret-pw", **extra}, format="json")

    def _enrol(self):
        self.client.force_authenticate(self.user)
        secret = self.client.post("/api/auth/2fa/setup/").json()["secret"]
        res = self.client.post("/api/auth/2fa/confirm/", {"code": pyotp.TOTP(secret).now()}, format="json")
        self.client.force_authenticate(None)
        return secret, res.json()["recovery_codes"]

    def test_five_wrong_codes_lock_the_account_even_for_the_right_code(self):
        secret, _ = self._enrol()
        for _ in range(5):
            self.assertEqual(self._login(totp_code="000000").status_code, 401)
        res = self._login(totp_code=pyotp.TOTP(secret).at(__import__("time").time() + 30))
        self.assertEqual(res.status_code, 429)
        self.assertEqual(res.json()["error"]["code"], "two_factor_locked")

    def test_lock_is_per_account_not_per_address(self):
        secret, _ = self._enrol()
        for i in range(5):
            self.client.post("/api/auth/login/", {"email": "u@example.com", "password": "Sup3r-secret-pw", "totp_code": "111111"}, format="json", REMOTE_ADDR=f"10.0.0.{i}")
        self.assertEqual(self._login(totp_code=pyotp.TOTP(secret).now()).status_code, 429)

    def test_an_authenticator_code_cannot_be_used_twice(self):
        import time

        secret, _ = self._enrol()
        code = pyotp.TOTP(secret).at(time.time() + 30)  # not the one enrolment just consumed
        self.assertEqual(self._login(totp_code=code).status_code, 200)
        self.assertEqual(self._login(totp_code=code).status_code, 401)  # replayed

    def test_a_right_code_clears_the_failure_count(self):
        import time

        secret, _ = self._enrol()
        for _ in range(4):
            self._login(totp_code="000000")
        self.assertEqual(self._login(totp_code=pyotp.TOTP(secret).at(time.time() + 30)).status_code, 200)
        for _ in range(4):
            self.assertEqual(self._login(totp_code="000000").status_code, 401)  # counter started over, so still not locked

    def test_login_without_2fa_is_unchanged(self):
        self.assertEqual(self._login().status_code, 200)

    def test_enrolment_needs_a_valid_code_and_returns_recovery_codes_once(self):
        self.client.force_authenticate(self.user)
        self.client.post("/api/auth/2fa/setup/")
        self.assertEqual(self.client.post("/api/auth/2fa/confirm/", {"code": "000000"}, format="json").status_code, 400)
        self.assertFalse(self.client.get("/api/auth/2fa/").json()["enabled"])
        self.client.force_authenticate(None)
        _, codes = self._enrol()
        self.assertEqual(len(codes), 8)

    def test_password_alone_is_not_enough_once_2fa_is_on(self):
        secret, _ = self._enrol()
        res = self._login()
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.json()["error"]["code"], "two_factor_required")
        self.assertNotIn("access", res.json())
        self.assertEqual(self._login(totp_code="000000").status_code, 401)
        self.assertEqual(self._login(totp_code=pyotp.TOTP(secret).now()).status_code, 200)

    def test_recovery_code_works_once(self):
        _, codes = self._enrol()
        self.assertEqual(self._login(totp_code=codes[0]).status_code, 200)
        self.assertEqual(self._login(totp_code=codes[0]).status_code, 401)

    def test_email_code_login_also_needs_2fa_and_keeps_the_email_code(self):
        secret, _ = self._enrol()
        code = generate_otp("email_login", "u@example.com")
        body = {"email": "u@example.com", "code": code}
        res = self.client.post("/api/auth/email-otp/verify/", body, format="json")
        self.assertEqual(res.json()["error"]["code"], "two_factor_required")
        res = self.client.post("/api/auth/email-otp/verify/", {**body, "totp_code": pyotp.TOTP(secret).now()}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertIn("access", res.json())

    def test_disable_needs_password_and_code(self):
        secret, _ = self._enrol()
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post("/api/auth/2fa/disable/", {"password": "wrong", "code": pyotp.TOTP(secret).now()}, format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/auth/2fa/disable/", {"password": "Sup3r-secret-pw", "code": "000000"}, format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/auth/2fa/disable/", {"password": "Sup3r-secret-pw", "code": pyotp.TOTP(secret).now()}, format="json").status_code, 200)
        self.client.force_authenticate(None)
        self.assertEqual(self._login().status_code, 200)


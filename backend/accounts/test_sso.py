from unittest.mock import Mock, patch

import pyotp
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts import twofactor
from accounts.models import User


def _emails(*items):
    res = Mock(status_code=200)
    res.json.return_value = list(items)
    return res


@override_settings(GITHUB_APP_CLIENT_ID="cid", GITHUB_APP_CLIENT_SECRET="sec", FRONTEND_URL="https://app.test", GOOGLE_OAUTH_CLIENT_ID="gid")
class GitHubLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()

    def _state(self):
        url = self.c.get("/api/auth/github/url/").json()["url"]
        self.assertIn("client_id=cid", url)
        self.assertIn("redirect_uri=https%3A%2F%2Fapp.test%2Fauth%2Fgithub%2Fcallback", url)
        return url.split("state=")[1].split("&")[0]

    def _login(self, emails, state=None):
        with patch("github_integration.client.exchange_oauth_code", return_value="tok"), patch("accounts.views.requests.get", return_value=emails):
            return self.c.post("/api/auth/github/", {"code": "c", "state": state or self._state()}, format="json")

    def test_new_user_is_created_from_the_primary_verified_email(self):
        res = self._login(_emails({"email": "other@x.test", "primary": False, "verified": True}, {"email": "Dev@X.test", "primary": True, "verified": True}))
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIn("access", res.json())
        self.assertTrue(User.objects.filter(email="dev@x.test").exists())

    def test_unverified_or_missing_primary_email_is_refused(self):
        self.assertEqual(self._login(_emails({"email": "a@x.test", "primary": True, "verified": False})).status_code, 400)
        self.assertFalse(User.objects.filter(email="a@x.test").exists())

    def test_state_is_required_and_single_use(self):
        ok = _emails({"email": "s@x.test", "primary": True, "verified": True})
        self.assertEqual(self._login(ok, state="forged").status_code, 400)
        state = self._state()
        self.assertEqual(self._login(ok, state=state).status_code, 200)
        self.assertEqual(self._login(ok, state=state).status_code, 400)  # replay

    def test_unconfigured_server_says_so(self):
        with override_settings(GITHUB_APP_CLIENT_ID=""):
            self.assertEqual(self.c.get("/api/auth/github/url/").status_code, 503)

    def test_branding_advertises_whether_github_login_works(self):
        self.assertTrue(self.c.get("/api/branding/").json()["github_login_enabled"])
        with override_settings(GITHUB_APP_CLIENT_SECRET=""):
            self.assertFalse(self.c.get("/api/branding/").json()["github_login_enabled"])


@override_settings(GITHUB_APP_CLIENT_ID="cid", GITHUB_APP_CLIENT_SECRET="sec", GOOGLE_OAUTH_CLIENT_ID="gid")
class SSOTwoFactorTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()
        self.user = User.objects.create_user(email="two@x.test", password="Sup3r-secret-pw")
        self.secret = pyotp.random_base32()
        twofactor.enable(self.user, self.secret)

    def _github(self):
        state = self.c.get("/api/auth/github/url/").json()["url"].split("state=")[1].split("&")[0]
        emails = _emails({"email": "two@x.test", "primary": True, "verified": True})
        with patch("github_integration.client.exchange_oauth_code", return_value="t"), patch("accounts.views.requests.get", return_value=emails):
            return self.c.post("/api/auth/github/", {"code": "c", "state": state}, format="json")

    def test_github_does_not_bypass_two_factor(self):
        res = self._github()
        self.assertEqual((res.status_code, res.json()["error"]["code"]), (401, "two_factor_required"))
        self.assertNotIn("access", res.json())
        pending = res.json()["pending_token"]
        bad = self.c.post("/api/auth/sso/2fa/", {"pending_token": pending, "totp_code": "000000"}, format="json")
        self.assertEqual(bad.status_code, 401)
        good = self.c.post("/api/auth/sso/2fa/", {"pending_token": pending, "totp_code": pyotp.TOTP(self.secret).now()}, format="json")
        self.assertEqual(good.status_code, 200)
        self.assertIn("access", good.json())
        self.assertEqual(self.c.post("/api/auth/sso/2fa/", {"pending_token": pending, "totp_code": pyotp.TOTP(self.secret).now()}, format="json").status_code, 400)  # single use

    def test_google_does_not_bypass_two_factor_either(self):
        info = Mock(status_code=200)
        info.json.return_value = {"aud": "gid", "email": "two@x.test", "email_verified": "true"}
        with patch("accounts.views.requests.get", return_value=info):
            res = self.c.post("/api/auth/google/", {"credential": "x"}, format="json")
        self.assertEqual((res.status_code, res.json()["error"]["code"]), (401, "two_factor_required"))

    def test_pending_token_dies_after_five_wrong_codes(self):
        pending = self._github().json()["pending_token"]
        for _ in range(5):
            self.c.post("/api/auth/sso/2fa/", {"pending_token": pending, "totp_code": "000000"}, format="json")
        right = self.c.post("/api/auth/sso/2fa/", {"pending_token": pending, "totp_code": pyotp.TOTP(self.secret).now()}, format="json")
        self.assertEqual(right.status_code, 400)

    def test_account_without_two_factor_signs_in_directly(self):
        twofactor.disable(self.user)
        self.assertEqual(self._github().status_code, 200)

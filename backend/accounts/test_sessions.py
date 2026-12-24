"""Sessions and accounts that someone else may have had a hand in."""
from unittest import mock

from django.test import TestCase, override_settings

from accounts.models import SSHPublicKey, User

OLD, NEW = "Stranger-pass-1!", "Brand-new-pass-2!"


class SessionTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()  # the sign-in rate limit counts across tests

    def login(self, password):
        return self.client.post("/api/auth/login/", {"email": "me@x.test", "password": password}, content_type="application/json")

    def me(self, access):
        return self.client.get("/api/auth/me/", HTTP_AUTHORIZATION=f"Bearer {access}").status_code

    def test_a_new_password_ends_the_other_sessions_and_keeps_this_one(self):
        from django.utils import timezone

        User.objects.create_user("me@x.test", OLD, email_verified_at=timezone.now())
        thief, mine = self.login(OLD).json(), self.login(OLD).json()
        res = self.client.post("/api/auth/change-password/", {"current_password": OLD, "new_password": NEW}, content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {mine['access']}")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.me(thief["access"]), 401)
        again = self.client.post("/api/auth/refresh/", {"refresh": thief["refresh"]}, content_type="application/json")
        self.assertTrue(again.status_code == 401 or self.me(again.json()["access"]) == 401)
        self.assertEqual(self.me(res.json()["access"]), 200)

    @override_settings(GOOGLE_OAUTH_CLIENT_ID="cid")
    def google(self, verified):
        with mock.patch("accounts.views.requests.get", return_value=mock.Mock(status_code=200, json=lambda: {"aud": "cid", "email": "me@x.test", "email_verified": verified})):
            return self.client.post("/api/auth/google/", {"credential": "t"}, content_type="application/json")

    def test_someone_who_registered_your_address_first_loses_access_when_you_prove_it_is_yours(self):
        user = User.objects.create_user("me@x.test", OLD)
        SSHPublicKey.objects.create(user=user, label="theirs", public_key="ssh-ed25519 AAAA", fingerprint="f")
        stranger = self.login(OLD).json()
        self.assertEqual(self.google("true").status_code, 200)
        self.assertEqual(self.login(OLD).status_code, 401)
        self.assertEqual(self.me(stranger["access"]), 401)
        self.assertFalse(SSHPublicKey.objects.exists())

    def test_two_factor_is_never_dropped(self):
        from accounts import twofactor

        user = User.objects.create_user("me@x.test", OLD)
        twofactor.enable(user, twofactor.new_secret())
        self.assertEqual(self.google("true").status_code, 401)
        user.refresh_from_db()
        self.assertTrue(twofactor.has_two_factor(user) and user.check_password(OLD))

    def test_a_proved_account_keeps_its_password(self):
        from django.utils import timezone

        User.objects.create_user("me@x.test", OLD, email_verified_at=timezone.now())
        self.google("true")
        self.assertEqual(self.login(OLD).status_code, 200)

    def test_google_must_have_verified_the_address(self):
        self.assertEqual(self.google("false").status_code, 400)

    def test_staff_signed_in_as_a_customer_cannot_take_a_backup(self):
        import uuid

        from rest_framework_simplejwt.tokens import RefreshToken

        user = User.objects.create_user("me@x.test", OLD)
        url = f"/api/environments/backups/{uuid.uuid4()}/download/"
        refresh = RefreshToken.for_user(user)
        self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}").status_code, 404)
        refresh["by_staff"] = True
        self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}").status_code, 403)


class SpreadsheetTests(TestCase):
    def test_a_customers_text_is_never_a_formula(self):
        from core.operator_more import _cell

        self.assertEqual(_cell('=HYPERLINK("http://x")'), "'=HYPERLINK(\"http://x\")")
        self.assertEqual(_cell("My shop"), "My shop")

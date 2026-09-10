from django.core.cache import cache
from django.test import TestCase

from core.otp import OTP_MAX_ATTEMPTS, generate_otp, verify_otp


class OTPTests(TestCase):
    def tearDown(self):
        cache.clear()

    def test_generate_then_verify_succeeds_once(self):
        code = generate_otp("test_purpose", "user-1")
        self.assertTrue(verify_otp("test_purpose", "user-1", code))
        self.assertFalse(verify_otp("test_purpose", "user-1", code))  # consumed

    def test_wrong_code_fails(self):
        generate_otp("test_purpose", "user-2")
        self.assertFalse(verify_otp("test_purpose", "user-2", "000000"))

    def test_purposes_are_isolated(self):
        code = generate_otp("purpose_a", "same-id")
        self.assertFalse(verify_otp("purpose_b", "same-id", code))
        self.assertTrue(verify_otp("purpose_a", "same-id", code))

    def test_lockout_after_max_attempts(self):
        code = generate_otp("test_purpose", "user-3")
        for _ in range(OTP_MAX_ATTEMPTS):
            self.assertFalse(verify_otp("test_purpose", "user-3", "wrong"))
        # Even the real code is now locked out.
        self.assertFalse(verify_otp("test_purpose", "user-3", code))

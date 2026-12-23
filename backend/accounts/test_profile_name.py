from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase


class ProfileNameTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("n@example.com", "password12345")
        self.client.force_authenticate(self.user)

    def test_set_and_read_back(self):
        r = self.client.patch("/api/auth/me/", {"first_name": " Ayyan ", "last_name": "Saddiqui"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me/").data["first_name"], "Ayyan")
        self.user.refresh_from_db()
        self.assertEqual(self.user.full_name, "Ayyan Saddiqui")

    def test_rejects_markup_and_long_names(self):
        self.assertEqual(self.client.patch("/api/auth/me/", {"first_name": "<b>x</b>"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch("/api/auth/me/", {"last_name": "a" * 61}, format="json").status_code, 400)

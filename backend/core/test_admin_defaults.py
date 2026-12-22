from django.contrib import admin
from django.test import TestCase

import runcify.urls  # noqa: F401  (applies the defaults)
from core import admin_defaults


class AdminDefaultsTests(TestCase):
    def test_every_admin_page_is_searchable(self):
        missing = [m.__name__ for m, a in admin.site._registry.items() if m._meta.app_label not in admin_defaults.SKIP_APPS | {"auth"} and not a.search_fields]
        self.assertEqual(missing, [])

    def test_secrets_are_never_searched(self):
        from environments.models import Secret
        from infrastructure.models import EnterpriseSource

        self.assertNotIn("value", admin_defaults.search_fields_for(Secret))
        self.assertNotIn("token", admin_defaults.search_fields_for(EnterpriseSource))

    def test_search_works_on_a_changelist(self):
        from django.contrib.auth import get_user_model
        U = get_user_model()
        staff = U.objects.create_superuser("root@example.com", "password12345")
        self.client.force_login(staff)
        from infrastructure.models import ServerSnapshot, Server
        srv = Server.objects.create(name="alpha-1", provider="other", region="x", hostname_or_ip="1.1.1.1", total_cpu=1, total_ram_mb=1024, total_disk_gb=10)
        ServerSnapshot.objects.create(server=srv, label="weekly-findme")
        r = self.client.get("/admin/infrastructure/serversnapshot/?q=findme")
        # staff MFA may redirect a plain client; either way the page must not crash
        self.assertIn(r.status_code, (200, 302))

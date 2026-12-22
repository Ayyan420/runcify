from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from environments.models import Domain, Environment
from infrastructure import dns
from infrastructure.models import DnsProvider, ManagedDnsRecord, Server
from projects.models import Project
from workspaces.models import Workspace


class FakeApi:
    calls = []

    def __init__(self, *a):
        pass

    def upsert(self, fqdn, ip):
        FakeApi.calls.append(("upsert", fqdn, ip))

    def remove(self, fqdn):
        FakeApi.calls.append(("remove", fqdn))

    def check(self):
        return 3


@override_settings(DEFAULT_ENVIRONMENT_DOMAIN="apps.example.com")
class DnsSyncTests(TestCase):
    def setUp(self):
        FakeApi.calls = []
        u = get_user_model().objects.create_user("o@example.com", "password12345")
        ws = Workspace.objects.create(name="W", owner=u)
        self.shared = Server.objects.create(name="s1", provider="other", region="x", hostname_or_ip="203.0.113.10", total_cpu=4, total_ram_mb=8000, total_disk_gb=100)
        self.other = Server.objects.create(name="s2", provider="other", region="y", hostname_or_ip="203.0.113.20", total_cpu=4, total_ram_mb=8000, total_disk_gb=100, is_dedicated=True)
        project = Project.objects.create(workspace=ws, name="shop")
        self.env = Environment.objects.create(project=project, kind="production", branch="main", server=self.other)
        Domain.objects.create(environment=self.env, hostname="shop.apps.example.com", kind="default_subdomain")
        d = DnsProvider.get()
        d.provider, d.zone, d.api_token, d.enabled = "CLOUDFLARE", "example.com", "tok", True
        d.save()

    def run_sync(self, wild="203.0.113.10"):
        with patch.dict(dns.PROVIDERS, {"CLOUDFLARE": FakeApi}), patch.object(dns, "wildcard_ip", return_value=wild):
            dns.sync_environment(self.env)

    def test_other_server_gets_its_own_record(self):
        self.run_sync()
        self.assertEqual(FakeApi.calls, [("upsert", "shop.apps.example.com", "203.0.113.20")])
        self.assertTrue(ManagedDnsRecord.objects.filter(fqdn="shop.apps.example.com").exists())

    def test_second_sync_is_a_no_op(self):
        self.run_sync()
        FakeApi.calls = []
        self.run_sync()
        self.assertEqual(FakeApi.calls, [])

    def test_back_on_wildcard_server_removes_only_our_record(self):
        self.run_sync()
        FakeApi.calls = []
        self.env.server = self.shared
        self.env.save()
        self.run_sync()
        self.assertEqual(FakeApi.calls, [("remove", "shop.apps.example.com")])
        self.assertFalse(ManagedDnsRecord.objects.exists())

    def test_never_touches_a_record_it_did_not_create(self):
        self.env.server = self.shared
        self.env.save()
        self.run_sync()
        self.assertEqual(FakeApi.calls, [])

    def test_disabled_does_nothing(self):
        DnsProvider.objects.update(enabled=False)
        self.run_sync()
        self.assertEqual(FakeApi.calls, [])

    def test_dns_failure_never_raises(self):
        class Boom(FakeApi):
            def upsert(self, *a):
                raise dns.DnsError("bad token")

        with patch.dict(dns.PROVIDERS, {"CLOUDFLARE": Boom}), patch.object(dns, "wildcard_ip", return_value="203.0.113.10"):
            dns.sync_environment(self.env)
        self.assertIn("bad token", DnsProvider.get().last_error)

    def test_deleting_the_environment_removes_its_records(self):
        self.run_sync()
        FakeApi.calls = []
        with patch.dict(dns.PROVIDERS, {"CLOUDFLARE": FakeApi}):
            self.env.delete()
        self.assertIn(("remove", "shop.apps.example.com"), FakeApi.calls)
        self.assertFalse(ManagedDnsRecord.objects.exists())

    def test_name_outside_zone_is_ignored(self):
        self.assertIsNone(dns.short_name("shop.other.org", "example.com"))
        self.assertEqual(dns.short_name("shop.apps.example.com", "example.com"), "shop.apps")

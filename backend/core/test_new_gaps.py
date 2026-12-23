import io
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from PIL import Image
from rest_framework.test import APIClient

from billing.tests import _ProjectFixtureTestCase
from branding.models import BrandConfig, HelpArticle, PageSeo
from infrastructure import cloud
from infrastructure.models import CloudProviderAccount, Server, ServerProvisionRequest


def picture(size=(400, 300), fmt="PNG", **kw):
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, fmt, **kw)
    out.seek(0)
    out.name = "me.png"
    return out


class ProfilePictureTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("p@example.com", "password12345")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_any_photo_becomes_a_small_square_without_its_metadata(self):
        exif = Image.Exif()
        exif[0x010E] = "SECRET-PLACE"
        res = self.client.post("/api/auth/me/avatar/", {"file": picture(fmt="JPEG", exif=exif)}, format="multipart")
        self.assertEqual(res.status_code, 200, res.content)
        self.user.refresh_from_db()
        stored = bytes(self.user.avatar)
        self.assertEqual(Image.open(io.BytesIO(stored)).size, (128, 128))
        self.assertNotIn(b"SECRET-PLACE", stored)
        self.assertTrue(self.client.get("/api/auth/me/").json()["avatar"].startswith("data:image/webp;base64,"))
        self.assertEqual(self.client.delete("/api/auth/me/avatar/").json()["avatar"], "")

    def test_other_files_are_refused(self):
        for content in (b"<svg onload=alert(1)>", b"MZ\x90", b""):
            fake = io.BytesIO(content)
            fake.name = "x.png"
            self.assertEqual(self.client.post("/api/auth/me/avatar/", {"file": fake}, format="multipart").status_code, 400)


class PublicContentTests(TestCase):
    def test_articles_and_page_seo_reach_the_site_and_hidden_pages_leave_the_sitemap(self):
        BrandConfig.objects.get_or_create(defaults={"product_name": "X"})
        HelpArticle.objects.create(title="Moving in", slug="moving-in", body="Hello")
        HelpArticle.objects.create(title="Draft", slug="draft", body="x", is_active=False)
        PageSeo.objects.create(path="/help", title="Help centre", description="d")
        PageSeo.objects.create(path="/terms", title="T", hide_from_search=True)
        data = APIClient().get("/api/branding/").json()
        self.assertEqual([a["slug"] for a in data["help_articles"]], ["moving-in"])
        self.assertEqual(data["page_seo"]["/help"]["title"], "Help centre")
        sitemap = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("/help</loc>", sitemap)
        self.assertNotIn("/terms</loc>", sitemap)

    def test_uploaded_logos_are_served_but_nothing_else(self):
        import tempfile
        from pathlib import Path

        root = Path(tempfile.mkdtemp())
        (root / "branding").mkdir()
        (root / "branding" / "logo.png").write_bytes(b"png")
        (root / "secret.txt").write_text("no")
        from django.urls import resolve

        match = resolve("/media/branding/logo.png")
        with patch.dict(match.kwargs, {"document_root": root / "branding"}):
            from django.test import RequestFactory

            self.assertEqual(match.func(RequestFactory().get("/"), **match.kwargs).status_code, 200)
        for path in ("/media/secret.txt", "/media/temp_imports/x.bin", "/media/branding/../secret.txt"):
            self.assertIn(self.client.get(path).status_code, (400, 404), path)


class ServerPowerTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        self.server = Server.objects.get()
        account = CloudProviderAccount.objects.create(name="aws", provider="aws_ec2", credential_secret_ref="env:X")
        ServerProvisionRequest.objects.create(account=account, name="m1", region="eu-central-1", instance_id="i-1", server=self.server, status="ready")
        self.server.refresh_from_db()
        self.api = MagicMock()

    def power(self, on, **kw):
        with patch("infrastructure.cloud.token_for", return_value="t"), patch("infrastructure.cloud.make_client", return_value=self.api):
            cloud.power(self.server, on, **kw)

    def test_off_is_refused_while_customers_run_there(self):
        self.project.environments.update(status="running")
        with self.assertRaisesRegex(cloud.ProvisioningError, "go offline"):
            self.power(False)
        self.api.power.assert_not_called()
        self.power(False, force=True)
        self.api.power.assert_called_once_with("i-1", False)
        self.server.refresh_from_db()
        self.assertEqual(self.server.status, "maintenance")

    def test_a_new_address_is_taken_over(self):
        self.api.get.return_value = {"ipv4": ["198.51.100.7"]}
        with patch("infrastructure.cloud.token_for", return_value="t"), patch("infrastructure.cloud.make_client", return_value=self.api):
            self.assertTrue(cloud.refresh_address(self.server))
            self.assertFalse(cloud.refresh_address(self.server))

    def test_only_superusers(self):
        staff = get_user_model().objects.create_user("st@example.com", "password12345", is_staff=True)
        c = APIClient()
        c.force_authenticate(staff)
        self.assertEqual(c.post(f"/api/operator/servers/{self.server.id}/power/", {"on": False}, format="json").status_code, 403)

    def test_the_billing_contact_hears_about_payments(self):
        from billing.tasks import billing_addresses

        for role, email in (("billing_viewer", "books@example.com"), ("developer", "dev@example.com")):
            self.project.members.create(user=get_user_model().objects.create_user(email, "password12345"), role=role)
        self.assertEqual(billing_addresses(self.project), ["owner@example.com", "books@example.com"])


class BackupZipTests(TestCase):
    def test_a_download_is_a_zip_with_sql_and_files(self):
        import base64
        import json
        import tarfile
        import zipfile

        from deployment_engine.database_backups import _wrap
        from environments.backup_export import to_zip

        def tar(name):
            out = io.BytesIO()
            with tarfile.open(fileobj=out, mode="w:gz") as t:
                info = tarfile.TarInfo(name)
                info.size = 2
                t.addfile(info, io.BytesIO(b"ok"))
            return base64.b64encode(out.getvalue()).decode()

        bundle = {"database_dump_b64": base64.b64encode(_wrap("postgres", "plain-sql", b"SELECT 1;")).decode(), "files_tar_gz_b64": tar("./note"),
                  "filestore_volume_tar_gz_b64": tar("./rc_abc/ab/abcdef")}
        with zipfile.ZipFile(io.BytesIO(to_zip(json.dumps(bundle).encode()))) as z:
            self.assertEqual(sorted(z.namelist()), ["dump.sql", "files/note", "filestore/ab/abcdef"])
        with zipfile.ZipFile(io.BytesIO(to_zip(_wrap("none", "none", b"")))) as z:
            self.assertEqual(z.namelist(), ["README.txt"])

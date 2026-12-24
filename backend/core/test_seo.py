from django.test import TestCase, override_settings

from branding.models import BrandConfig, FaqItem


@override_settings(FRONTEND_URL="https://paas.example.com/")
class SeoFilesTests(TestCase):
    def test_robots_hides_private_areas_and_points_to_the_sitemap(self):
        body = self.client.get("/robots.txt").content.decode()
        self.assertIn("Disallow: /dashboard", body)
        self.assertIn("Sitemap: https://paas.example.com/sitemap.xml", body)

    def test_sitemap_lists_public_pages_with_the_configured_host(self):
        res = self.client.get("/sitemap.xml")
        self.assertEqual(res["Content-Type"].split(";")[0], "application/xml")
        self.assertIn("<loc>https://paas.example.com/signup</loc>", res.content.decode())
        self.assertNotIn("/dashboard", res.content.decode())

    def test_llms_txt_uses_brand_and_faq(self):
        BrandConfig.objects.create(product_name="Acme Cloud", support_email="s@x.test", seo_description="Hosting for agencies.")
        FaqItem.objects.create(question="Is there a trial?", answer="Yes, 7 days.")
        body = self.client.get("/llms.txt").content.decode()
        self.assertTrue(body.startswith("# Acme Cloud"))
        self.assertIn("> Hosting for agencies.", body)
        self.assertIn("Yes, 7 days.", body)

    def test_llms_txt_works_before_any_branding_exists(self):
        self.assertIn("# Runcify", self.client.get("/llms.txt").content.decode())

    def test_site_ownership_files_only_for_the_configured_codes(self):
        self.assertEqual(self.client.get("/google0123456789abcdef.html").status_code, 404)
        self.assertEqual(self.client.get("/BingSiteAuth.xml").status_code, 404)
        BrandConfig.objects.create(google_site_verification="google0123456789abcdef.html", bing_site_verification="A<B")
        self.assertEqual(self.client.get("/google0123456789abcdef.html").content, b"google-site-verification: google0123456789abcdef.html")
        self.assertEqual(self.client.get("/google0123456789abcdee.html").status_code, 404)
        self.assertIn(b"<user>A&lt;B</user>", self.client.get("/BingSiteAuth.xml").content)

    def test_own_products_are_listed_last_with_the_newest_version_first(self):
        from branding.models import SourceStack

        SourceStack.objects.create(key="erp", label="ERP", repo_full_name="a/b", versions={"9.0": "x", "10.0": "y", "1.0": "z"}, staff_only=False)
        rows = self.client.get("/api/branding/stacks/").json()["results"]
        self.assertEqual(rows[-1]["stack"], "source:erp")
        self.assertEqual(rows[-1]["versions"], ["10.0", "9.0", "1.0"])

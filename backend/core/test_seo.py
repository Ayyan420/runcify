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

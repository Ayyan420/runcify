from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from branding.models import BrandConfig, ContactMessage, DatabaseOption, EmailConfig, PlatformConfig, SocialLink, StackConfig, TeamMember


class DatabaseCatalogTests(TestCase):
    def test_fallback_catalog_uses_open_source_builtin_choices(self):
        res = APIClient().get("/api/branding/databases/")

        self.assertEqual(res.status_code, 200)
        keys = {row["key"] for row in res.data["results"]}
        self.assertIn("postgres", keys)
        self.assertIn("mysql", keys)
        self.assertIn("mariadb", keys)
        self.assertIn("mongodb", keys)
        self.assertIn("valkey", keys)
        self.assertIn("minio", keys)
        self.assertIn("external", keys)
        self.assertNotIn("redis", keys)

    def test_active_database_rows_control_catalog(self):
        DatabaseOption.objects.update_or_create(key="valkey", defaults={"label": "Valkey", "is_active": True})
        DatabaseOption.objects.update_or_create(key="redis", defaults={"label": "Redis", "is_active": False})
        DatabaseOption.objects.exclude(key__in=["valkey", "redis"]).update(is_active=False)

        res = APIClient().get("/api/branding/databases/")

        self.assertEqual(res.status_code, 200)
        self.assertEqual([row["key"] for row in res.data["results"]], ["valkey"])

    def test_stack_catalog_exposes_database_rules(self):
        StackConfig.objects.create(
            stack="odoo",
            label="Odoo",
            allowed_database_keys=["postgres"],
            default_database_key="postgres",
            is_active=True,
        )

        res = APIClient().get("/api/branding/stacks/")

        self.assertEqual(res.status_code, 200)
        row = res.data["results"][0]
        self.assertEqual(row["allowed_database_keys"], ["postgres"])
        self.assertEqual(row["default_database_key"], "postgres")


class BrandingCurrencyTests(TestCase):
    def test_branding_exposes_platform_currency(self):
        BrandConfig.objects.create(
            product_name="Runcify",
            support_email="support@example.com",
            default_environment_domain="apps.example.com",
        )
        PlatformConfig.objects.create(currency_code="GBP")

        res = APIClient().get("/api/branding/")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["currency_code"], "GBP")


class ContactMessageTests(TestCase):
    def test_contact_message_marks_notified_on_real_delivery(self):
        BrandConfig.objects.create(
            product_name="Runcify",
            support_email="support@example.com",
            default_environment_domain="apps.example.com",
        )
        EmailConfig.objects.create(provider="custom_smtp", enabled=True, host="smtp.example.com")

        with patch("django.core.mail.EmailMessage.send", return_value=1):
            res = APIClient().post(
                "/api/branding/contact/",
                {"name": "Customer", "email": "customer@example.com", "message": "I need help with Odoo hosting."},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["sent"], True)
        message = ContactMessage.objects.get(email="customer@example.com")
        self.assertTrue(message.notified)

    def test_contact_message_not_marked_notified_without_email_config(self):
        """
        No EmailConfig row means send_platform_email falls back to console
        output rather than a real send -- the message is still saved, but
        `notified` must stay False so an Ops Panel user can tell the
        difference between "actually emailed" and "just logged".
        """
        BrandConfig.objects.create(
            product_name="Runcify",
            support_email="support@example.com",
            default_environment_domain="apps.example.com",
        )

        res = APIClient().post(
            "/api/branding/contact/",
            {"name": "Customer", "email": "customer@example.com", "message": "I need help with Odoo hosting."},
            format="json",
        )

        self.assertEqual(res.status_code, 200, res.data)
        message = ContactMessage.objects.get(email="customer@example.com")
        self.assertFalse(message.notified)

    def test_contact_message_is_persisted_even_without_support_email(self):
        """
        A submission must never be lost just because support_email isn't
        configured yet -- it's recorded and visible under Ops Panel ->
        Contact messages regardless of whether the notification email
        could be sent.
        """
        res = APIClient().post(
            "/api/branding/contact/",
            {"name": "Customer", "email": "customer@example.com", "message": "I need help with Odoo hosting."},
            format="json",
        )

        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data["sent"])
        message = ContactMessage.objects.get(email="customer@example.com")
        self.assertEqual(message.name, "Customer")
        self.assertFalse(message.notified)

    def test_short_message_rejected(self):
        res = APIClient().post(
            "/api/branding/contact/",
            {"name": "Customer", "email": "customer@example.com", "message": "too short"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(ContactMessage.objects.count(), 0)


class BrandConfigMarketingContentTests(TestCase):
    def test_branding_exposes_seo_social_links_and_team(self):
        BrandConfig.objects.create(
            product_name="Runcify",
            support_email="support@example.com",
            default_environment_domain="apps.example.com",
            seo_title="Runcify -- deploy anything",
            seo_description="A managed deployment platform.",
        )
        SocialLink.objects.create(platform="github", url="https://github.com/example", is_active=True)
        SocialLink.objects.create(platform="linkedin", url="https://linkedin.com/company/example", is_active=False)
        TeamMember.objects.create(name="Ada Operator", role_title="Founder", is_active=True)

        res = APIClient().get("/api/branding/")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["seo_title"], "Runcify -- deploy anything")
        self.assertEqual(res.data["seo_description"], "A managed deployment platform.")
        # Only the active social link is exposed.
        platforms = [link["platform"] for link in res.data["social_links"]]
        self.assertEqual(platforms, ["github"])
        self.assertEqual(res.data["team_members"][0]["name"], "Ada Operator")

    def test_logo_upload_wins_over_logo_url(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        brand = BrandConfig.objects.create(
            product_name="Runcify",
            support_email="support@example.com",
            default_environment_domain="apps.example.com",
            logo_url="https://cdn.example.com/logo.png",
        )
        brand.logo = SimpleUploadedFile("logo.png", b"fake-image-bytes", content_type="image/png")
        brand.save()

        res = APIClient().get("/api/branding/")

        self.assertEqual(res.status_code, 200)
        self.assertIn("/media/branding/logo/", res.data["logo_url"])


class PlatformBackupTests(TestCase):
    """
    branding/platform_backup.py: Runcify's own database backup -- distinct
    from everything in environments/, which backs up *customer*
    environments. Nothing backed up the platform's own database before
    this. Mocks _dump_platform_database's actual pg_dump/docker call (an
    external process, not appropriate to shell out to in a unit test) but
    exercises the real orchestration (storage.save_platform, PlatformBackupRecord
    creation, retention pruning) against a real local-directory storage
    backend and real filesystem, same as environments.tests.ScheduledBackupPruningTests.
    """

    def setUp(self):
        self.platform = PlatformConfig.objects.create(backup_target="local_directory", backup_local_directory="/tmp/runcify-platform-backup-tests")

    def tearDown(self):
        import shutil
        shutil.rmtree("/tmp/runcify-platform-backup-tests", ignore_errors=True)

    def test_backup_creates_record_and_writes_file(self):
        from branding.platform_backup import backup_platform_database

        with patch("branding.platform_backup._dump_platform_database", return_value=b"fake-dump-bytes"):
            record = backup_platform_database()

        self.assertEqual(record.size_bytes, len(b"fake-dump-bytes"))
        from environments.backup_storage import decrypt_backup

        with open(record.storage_key, "rb") as f:
            on_disk = f.read()
        self.assertNotIn(b"fake-dump-bytes", on_disk)  # encrypted at rest
        self.assertEqual(decrypt_backup(on_disk), b"fake-dump-bytes")

    def test_prune_keeps_only_the_most_recent_n(self):
        from branding.models import PlatformBackupRecord
        from branding.platform_backup import backup_platform_database, prune_platform_backups

        records = []
        with patch("branding.platform_backup._dump_platform_database", return_value=b"x"):
            for _ in range(5):
                records.append(backup_platform_database())

        import datetime
        for i, record in enumerate(records):
            PlatformBackupRecord.objects.filter(id=record.id).update(
                created_at=datetime.datetime(2026, 1, i + 1, tzinfo=datetime.timezone.utc)
            )

        prune_platform_backups(2)

        remaining = set(PlatformBackupRecord.objects.values_list("id", flat=True))
        self.assertEqual(remaining, {records[-1].id, records[-2].id})
        # The pruned files are actually gone from disk, not just the DB rows.
        import os
        self.assertFalse(os.path.exists(records[0].storage_key))

    def test_zero_retention_keeps_everything(self):
        from branding.models import PlatformBackupRecord
        from branding.platform_backup import backup_platform_database, prune_platform_backups

        with patch("branding.platform_backup._dump_platform_database", return_value=b"x"):
            for _ in range(3):
                backup_platform_database()

        prune_platform_backups(0)

        self.assertEqual(PlatformBackupRecord.objects.count(), 3)

    def test_run_platform_backup_task_skips_when_disabled(self):
        from branding.models import PlatformBackupRecord
        from branding.tasks import run_platform_backup

        self.platform.self_backup_enabled = False
        self.platform.save(update_fields=["self_backup_enabled"])

        with patch("branding.tasks.backup_platform_database") as mock_backup:
            run_platform_backup()

        mock_backup.assert_not_called()
        self.assertEqual(PlatformBackupRecord.objects.count(), 0)

    def test_run_platform_backup_task_prunes_even_when_backup_fails(self):
        from environments.backup_storage import BackupStorageError

        with patch("branding.tasks.backup_platform_database", side_effect=BackupStorageError("boom")), \
                patch("branding.tasks.prune_platform_backups") as mock_prune:
            from branding.tasks import run_platform_backup

            with self.assertRaises(BackupStorageError):
                run_platform_backup()

        mock_prune.assert_called_once_with(self.platform.self_backup_retention_count)

    def test_run_platform_backup_task_alerts_the_operator_on_failure(self):
        """
        This is the whole business's database, not one customer's app --
        before branding/alerts.py, a failed platform backup left nothing
        but an unmonitored Celery task failure. Confirms the real alert
        path fires with the actual failure reason.
        """
        from environments.backup_storage import BackupStorageError

        with patch("branding.tasks.backup_platform_database", side_effect=BackupStorageError("disk full")), \
                patch("branding.tasks.alert_operator") as mock_alert:
            from branding.tasks import run_platform_backup

            with self.assertRaises(BackupStorageError):
                run_platform_backup()

        mock_alert.assert_called_once()
        args = mock_alert.call_args[0]
        self.assertIn("backup", args[0].lower())
        self.assertIn("disk full", args[1])


class LandingContentTests(TestCase):
    def test_defaults_are_empty_so_the_built_in_page_is_used(self):
        data = self.client.get("/api/branding/").json()
        self.assertEqual((data["hero_title"], data["faqs"]), ("", []))

    def test_operator_edits_reach_the_public_api_and_inactive_ones_do_not(self):
        from branding.models import BrandConfig, FaqItem

        BrandConfig.objects.create(product_name="Acme Cloud", support_email="s@x.test", hero_title="Ship faster", hero_subtitle="Sub")
        FaqItem.objects.create(question="Q2?", answer="A2", sort_order=2)
        FaqItem.objects.create(question="Q1?", answer="A1", sort_order=1)
        FaqItem.objects.create(question="Hidden?", answer="no", is_active=False)
        data = self.client.get("/api/branding/").json()
        self.assertEqual((data["hero_title"], data["hero_subtitle"]), ("Ship faster", "Sub"))
        self.assertEqual([f["q"] for f in data["faqs"]], ["Q1?", "Q2?"])


class FeatureCardTests(TestCase):
    def test_cards_reach_the_public_api_in_order_and_hidden_ones_do_not(self):
        from branding.models import BrandConfig, FeatureCard

        BrandConfig.objects.create(product_name="Acme Cloud", support_email="s@x.test")
        FeatureCard.objects.create(title="Second", text="b", sort_order=2, icon="rocket")
        FeatureCard.objects.create(title="First", text="a", sort_order=1, wide=True, tags="Fast, Safe ,")
        FeatureCard.objects.create(title="Hidden", text="c", is_active=False)
        cards = self.client.get("/api/branding/").json()["features"]
        self.assertEqual([c["title"] for c in cards], ["First", "Second"])
        self.assertEqual((cards[0]["wide"], cards[0]["tags"]), (True, ["Fast", "Safe"]))

    def test_no_cards_means_the_built_in_ones(self):
        self.assertEqual(self.client.get("/api/branding/").json()["features"], [])


class ComparisonRowTests(TestCase):
    def setUp(self):
        from branding.models import BrandConfig

        BrandConfig.objects.create(product_name="Acme")

    def test_seeded_rows_are_served_and_editable(self):
        from branding.models import ComparisonRow

        self.assertTrue(ComparisonRow.objects.exists())
        data = self.client.get("/api/branding/").json()
        self.assertEqual(len(data["comparison"]["names"]), 3)
        self.assertEqual(data["comparison"]["rows"][0]["ours"], True)

    def test_no_rows_hides_the_table(self):
        from branding.models import ComparisonRow

        ComparisonRow.objects.all().delete()
        self.assertEqual(self.client.get("/api/branding/").json()["comparison"], {"names": [], "rows": []})

    def test_yes_no_become_booleans_and_text_stays(self):
        from branding.models import ComparisonRow

        ComparisonRow.objects.all().delete()
        ComparisonRow.objects.create(feature="X", ours="Yes", other_1="no", other_2="Partial", other_3="")
        row = self.client.get("/api/branding/").json()["comparison"]["rows"][0]
        self.assertEqual((row["ours"], row["others"]), (True, [False, "Partial", ""]))


class FooterAndSeoTests(TestCase):
    def setUp(self):
        BrandConfig.objects.create(product_name="Acme", support_email="a@b.test", footer_tagline="Hosting by Acme", copyright_name="Acme Ltd", seo_twitter_handle="acme")

    def test_branding_api_has_footer_links_credit_and_seo_fields(self):
        from branding.models import FooterLink
        FooterLink.objects.create(group="Company", label="About", url="/about", sort_order=1)
        FooterLink.objects.create(group="Company", label="Hidden", url="/x", is_active=False)
        FooterLink.objects.create(group="Docs", label="Guide", url="https://example.test/docs", new_tab=True)
        data = self.client.get("/api/branding/").json()
        self.assertEqual([(l["group"], l["label"]) for l in data["footer_links"]], [("Company", "About"), ("Docs", "Guide")])
        self.assertEqual((data["footer_tagline"], data["copyright_name"], data["seo_twitter_handle"]), ("Hosting by Acme", "Acme Ltd", "acme"))

    def test_footer_links_are_editable_in_the_admin(self):
        from django.contrib import admin
        from branding.models import FooterLink
        self.assertIn(FooterLink, admin.site._registry)


class TeamAndContactTextTests(TestCase):
    def test_home_page_team_and_contact_texts_come_from_the_admin(self):
        BrandConfig.objects.create(product_name="Acme", support_email="a@b.test", team_title="Meet Acme", contact_title="Say hello", contact_response_text="Within a day", contact_enterprise_title="Big plans", contact_enterprise_text="Call us")
        data = self.client.get("/api/branding/").json()
        self.assertEqual((data["team_title"], data["contact_title"], data["contact_response_text"], data["contact_enterprise_title"], data["contact_enterprise_text"]), ("Meet Acme", "Say hello", "Within a day", "Big plans", "Call us"))
        self.assertEqual(data["team_intro"], "")  # blank means the page uses its built-in text

    def test_fallback_has_the_same_keys_so_the_page_never_breaks(self):
        data = self.client.get("/api/branding/").json()  # no brand row yet
        for key in ("team_title", "team_intro", "contact_title", "contact_intro", "contact_response_text", "footer_links", "footer_tagline"):
            self.assertIn(key, data)

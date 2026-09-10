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
        with open(record.storage_key, "rb") as f:
            self.assertEqual(f.read(), b"fake-dump-bytes")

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

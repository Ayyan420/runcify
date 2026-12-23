import tempfile

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import override_settings

from branding.models import PlatformConfig
from environments import tasks
from environments.backup_storage import checksum, get_backup_storage, get_copy_storage, read_backup
from environments.models import BackupRecord, Environment
from projects.models import Project
from workspaces.models import Workspace


class BackupCopyTests(TestCase):
    def setUp(self):
        self.a, self.b = tempfile.mkdtemp(), tempfile.mkdtemp()
        owner = get_user_model().objects.create_user("o@example.com", "password12345")
        ws = Workspace.objects.create(name="W", owner=owner)
        self.env = Environment.objects.create(project=Project.objects.create(workspace=ws, name="shop"), kind="production", branch="main")
        self.platform = PlatformConfig.objects.first() or PlatformConfig.objects.create()
        self.platform.backup_target, self.platform.backup_local_directory = "local_directory", self.a
        self.platform.backup_copy_target = ""
        self.platform.save()

    def make(self):
        primary = get_backup_storage(self.platform)
        data = b"hello dump"
        key, size = primary.save(self.env, data)
        return BackupRecord.objects.create(environment=self.env, kind="manual", storage_key=key, size_bytes=size, checksum=checksum(data))

    def enable_copy(self):
        # same kind of storage is refused, so the copy lives under a different target name pointing at another folder
        self.platform.backup_copy_target = "s3"
        self.platform.save()

    def test_no_copy_target_means_no_copy(self):
        self.make()
        self.assertIsNone(get_copy_storage(self.platform))
        self.assertEqual(tasks.copy_backups_to_second_storage(), 0)

    def test_same_target_is_ignored(self):
        self.platform.backup_copy_target = "local_directory"
        self.assertIsNone(get_copy_storage(self.platform))

    def test_copy_verify_and_fallback(self):
        from unittest.mock import patch

        from environments.backup_storage import EncryptedBackupStorage, LocalDirectoryBackupStorage

        b = self.make()
        self.enable_copy()
        second = EncryptedBackupStorage(LocalDirectoryBackupStorage(self.b))
        with patch("environments.backup_storage.get_copy_storage", return_value=second), \
             patch("environments.tasks.get_copy_storage", create=True, return_value=second):
            self.assertEqual(tasks.copy_backups_to_second_storage(), 1)
            b.refresh_from_db()
            self.assertIsNotNone(b.copied_at)
            self.assertNotEqual(b.copy_storage_key, b.storage_key)
            self.assertEqual(tasks.verify_backup_copies(), 1)
            b.refresh_from_db()
            self.assertIsNotNone(b.copy_verified_at)
            # lose the main copy -> reading still works through the second one
            import os
            os.remove(b.storage_key)
            self.assertEqual(read_backup(self.platform, b), b"hello dump")
            # corrupt the copy -> verification clears it so it is copied again
            b.copy_verified_at = None
            b.save()
            open(b.copy_storage_key, "wb").write(b"garbage")
            self.assertEqual(tasks.verify_backup_copies(), 0)
            b.refresh_from_db()
            self.assertIsNone(b.copied_at)

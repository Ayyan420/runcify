from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from branding.models import PlatformConfig
from environments import tasks
from environments.models import BackupRecord, Environment
from projects.models import Project
from workspaces.models import Workspace


class RetentionByAgeTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user("o@example.com", "password12345")
        ws = Workspace.objects.create(name="W", owner=owner)
        self.env = Environment.objects.create(project=Project.objects.create(workspace=ws, name="shop"), kind="production", branch="main")
        self.platform = PlatformConfig.objects.first() or PlatformConfig.objects.create()
        self.storage = MagicMock()

    def make(self, kind, days_old):
        b = BackupRecord.objects.create(environment=self.env, kind=kind, storage_key=f"{kind}-{days_old}")
        BackupRecord.objects.filter(pk=b.pk).update(created_at=timezone.now() - timedelta(days=days_old))
        return b

    def run_prune(self):
        with patch("environments.tasks.get_backup_storage", return_value=self.storage):
            return tasks.prune_backups_by_age()

    def test_old_manual_and_safety_backups_are_removed_but_young_ones_stay(self):
        old_manual, young_manual = self.make("manual", 45), self.make("manual", 5)
        old_safety, young_safety = self.make("pre_migration", 10), self.make("pre_migration", 2)
        sched = self.make("scheduled", 400)
        self.assertEqual(self.run_prune(), 2)
        remaining = set(BackupRecord.objects.values_list("id", flat=True))
        self.assertEqual(remaining, {young_manual.id, young_safety.id, sched.id})
        self.assertEqual(self.storage.delete.call_count, 2)

    def test_switching_deletion_off_keeps_everything(self):
        self.platform.delete_expired_backups = False
        self.platform.save()
        self.make("manual", 90)
        self.assertEqual(self.run_prune(), 0)
        self.assertEqual(BackupRecord.objects.count(), 1)

    def test_a_failed_delete_keeps_the_record(self):
        self.storage.delete.side_effect = RuntimeError("storage down")
        self.make("manual", 90)
        self.assertEqual(self.run_prune(), 0)
        self.assertEqual(BackupRecord.objects.count(), 1)

    def test_the_newest_scheduled_backups_are_never_pruned(self):
        from billing.models import Plan

        plan = Plan(backup_retention_daily=1, backup_retention_weekly=0)
        ids = [self.make("scheduled", d).id for d in (1, 2, 3, 4, 5, 6)]
        self.platform.keep_newest_scheduled_backups = 3
        self.platform.save()
        tasks._prune_scheduled_backups(self.env, plan, self.storage)
        self.assertEqual(set(BackupRecord.objects.values_list("id", flat=True)), set(ids[:3]))

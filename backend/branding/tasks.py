"""
branding/platform_backup.py's Celery entry point -- runs Runcify's own
database backup on a schedule, same shape as environments/tasks.py's
run_scheduled_backups but for the platform's own data, not a customer's.
"""

from celery import shared_task

from branding.models import PlatformConfig
from branding.platform_backup import backup_platform_database, prune_platform_backups
from environments.backup_storage import BackupStorageError


@shared_task
def run_platform_backup():
    platform = PlatformConfig.objects.first()
    if not platform or not platform.self_backup_enabled:
        return
    try:
        backup_platform_database()
    except BackupStorageError:
        # A failed platform backup is serious enough to want a real alert
        # in production (paging/Sentry, per docs/dev/10-operations-
        # runbook.md), not silently swallowed -- re-raise so Celery marks
        # the task failed and it shows up wherever task failures are
        # already monitored, rather than inventing a new, untested
        # notification path here.
        raise
    finally:
        prune_platform_backups(platform.self_backup_retention_count)

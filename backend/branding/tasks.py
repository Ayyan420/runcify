"""
branding/platform_backup.py's Celery entry point -- runs Runcify's own
database backup on a schedule, same shape as environments/tasks.py's
run_scheduled_backups but for the platform's own data, not a customer's.
"""

from celery import shared_task

from branding.alerts import alert_operator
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
    except BackupStorageError as exc:
        # This is the whole business's database, not one customer's app --
        # the most serious backup failure this codebase can have. Real
        # email alert via branding/alerts.py (the same proven Gmail SMTP
        # path already used for customer email), plus re-raise so Celery
        # still marks the task failed for whatever task-failure monitoring
        # exists on top of that.
        alert_operator("Runcify's own database backup failed", str(exc))
        raise
    finally:
        prune_platform_backups(platform.self_backup_retention_count)

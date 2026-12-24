import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "runcify.settings")

app = Celery("runcify")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
# environments/odoo_tasks.py isn't named `tasks.py`, so it needs its own
# autodiscover call -- otherwise the worker process never registers
# run_odoo_deployment even though the web process can still import it fine.
app.autodiscover_tasks(related_name="odoo_tasks")
# Same reasoning for environments/dedicated_migration_tasks.py.
app.autodiscover_tasks(related_name="dedicated_migration_tasks")
app.autodiscover_tasks(related_name="maintenance")
app.autodiscover_tasks(related_name="monitoring")
app.autodiscover_tasks(related_name="accesslog")
app.autodiscover_tasks(related_name="waker")
app.autodiscover_tasks(related_name="long_ops")
app.conf.imports = ["deployment_engine.remote"]  # not a Django app of its own, so autodiscovery does not look there
# A task in a file that is not listed here fails only in production ("unregistered task"). core/test_celery_tasks.py checks the list.

# docs/dev/07-billing-state-machine.md: "nightly reconciliation job" --
# expires trials, escalates past_due -> suspended, purges deleted grace
# windows. Runs via celery-beat, per docs/install/05-runcify-app-deployment.md
# ("never scale celery-beat beyond 1 replica").
app.conf.beat_schedule = {
    "environments-copy-backups": {"task": "environments.tasks.copy_backups_to_second_storage", "schedule": crontab(minute=20)},
    "environments-verify-backup-copies": {"task": "environments.tasks.verify_backup_copies", "schedule": crontab(day_of_week="monday", hour=4, minute=10)},
    "environments-extra-copies": {"task": "environments.tasks.copy_backups_to_extra_storages", "schedule": crontab(minute=35)},
    "environments-verify-extra-copies": {"task": "environments.tasks.verify_extra_copies", "schedule": crontab(day_of_week="tuesday", hour=4, minute=10)},
    "environments-purge-deleted-backups": {"task": "environments.tasks.purge_deleted_project_backups", "schedule": crontab(hour=4, minute=40)},
    "environments-certificates": {"task": "environments.monitoring.check_certificates", "schedule": crontab(hour=6, minute=20)},
    "environments-guard-mail": {"task": "environments.maintenance.guard_mail", "schedule": crontab(minute="*/15")},
    "environments-guard-neighbours": {"task": "environments.maintenance.guard_neighbours", "schedule": crontab(minute="*/5")},
    "infrastructure-dedicated-servers": {"task": "infrastructure.tasks.check_dedicated_servers", "schedule": crontab(minute=50)},
    "infrastructure-server-load": {"task": "infrastructure.tasks.check_server_load", "schedule": crontab(minute="*/5")},
    "support-housekeeping": {"task": "support.tasks.close_quiet_tickets", "schedule": crontab(hour=5, minute=10)},
    "infrastructure-refresh-snapshots": {"task": "infrastructure.tasks.refresh_snapshots", "schedule": crontab(minute="*/15")},
    "infrastructure-weekly-snapshots": {"task": "infrastructure.tasks.weekly_server_snapshots", "schedule": crontab(day_of_week="sunday", hour=3, minute=30)},
    "billing-nightly-reconciliation": {
        "task": "billing.tasks.nightly_reconciliation",
        "schedule": crontab(hour=2, minute=0),
    },
    # docs/dev/16-backup-schedules.md: hourly cadence is coarse enough that
    # even the highest scheduled_backups_per_day (a few per day) stays
    # accurate to within an hour, without running every few minutes.
    "environments-scheduled-backups": {
        "task": "environments.tasks.run_scheduled_backups",
        "schedule": crontab(minute=0),
    },
    # branding/platform_backup.py: backs up Runcify's OWN database (every
    # account, project, subscription, billing record), not any customer
    # environment -- distinct from the task above. Daily, off-peak.
    "platform-database-backup": {
        "task": "branding.tasks.run_platform_backup",
        "schedule": crontab(hour=3, minute=0),
    },
    # infrastructure/tasks.py: warns a project owner nearing their own
    # storage quota, and alerts the operator once a shared server drops to
    # PlatformConfig.min_free_disk_percent free -- same hourly cadence as
    # backups, since disk usage doesn't change fast enough to need finer.
    "environments-metric-samples": {
        "task": "environments.monitoring.collect_metric_samples",
        "schedule": crontab(minute="*"),
    },
    "environments-access-log": {
        "task": "environments.accesslog.ingest_access_log",
        "schedule": crontab(minute="*"),
    },
    "environments-uptime-probes": {
        "task": "environments.monitoring.run_uptime_probes",
        "schedule": crontab(minute="*/5"),
    },
    "environments-sleep-idle": {
        "task": "environments.maintenance.sleep_idle_environments",
        "schedule": crontab(minute="*/15"),
    },
    "servers-cleanup": {
        "task": "environments.maintenance.cleanup_servers",
        "schedule": crontab(hour=4, minute=15),
    },
    "infrastructure-storage-capacity-check": {
        "task": "infrastructure.tasks.check_storage_capacity",
        "schedule": crontab(minute=30),
    },
}

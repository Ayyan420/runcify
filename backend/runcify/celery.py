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

# docs/dev/07-billing-state-machine.md: "nightly reconciliation job" --
# expires trials, escalates past_due -> suspended, purges deleted grace
# windows. Runs via celery-beat, per docs/install/05-runcify-app-deployment.md
# ("never scale celery-beat beyond 1 replica").
app.conf.beat_schedule = {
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
    "infrastructure-storage-capacity-check": {
        "task": "infrastructure.tasks.check_storage_capacity",
        "schedule": crontab(minute=30),
    },
}

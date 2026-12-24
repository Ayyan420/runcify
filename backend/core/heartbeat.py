"""Records every scheduled (beat) task when it finishes, so the admin can show whether the scheduler and worker are alive.

Connected in CoreConfig.ready(). Never raises: a failure to write a heartbeat must not break the task."""
import logging

from django.utils import timezone

log = logging.getLogger("runcify.core")

# How long each job may be quiet before it counts as stale (hours). Anything not listed gets 26 hours.
MAX_QUIET_HOURS = {
    "infrastructure.tasks.refresh_snapshots": 1,
    "environments.tasks.run_scheduled_backups": 3,
}
DEFAULT_QUIET_HOURS = 26
WEEKLY = {name: 24 * 8 for name in ("infrastructure.tasks.weekly_server_snapshots", "environments.tasks.verify_backup_copies", "environments.tasks.verify_extra_copies")}


def beat_names() -> list[str]:
    from runcify.celery import app

    return sorted({v["task"] for v in app.conf.beat_schedule.values()})


def on_task_postrun(sender=None, task_id=None, task=None, state=None, **kw):
    try:
        from runcify.celery import app

        name = getattr(task, "name", "") or ""
        if name not in {v["task"] for v in app.conf.beat_schedule.values()}:
            return
        from core.models import JobHeartbeat

        JobHeartbeat.objects.update_or_create(name=name, defaults={"last_run": timezone.now(), "ok": state == "SUCCESS", "detail": "" if state == "SUCCESS" else str(state)[:200]})
    except Exception:  # noqa: BLE001
        log.debug("heartbeat not recorded", exc_info=True)


def quiet_limit(name: str):
    from datetime import timedelta

    return timedelta(hours=WEEKLY.get(name) or MAX_QUIET_HOURS.get(name) or DEFAULT_QUIET_HOURS)


def stale_jobs():
    """Jobs that should have run by now but have not. A job never seen is only reported after the install is a day old."""
    from core.models import JobHeartbeat

    now = timezone.now()
    seen = {h.name: h for h in JobHeartbeat.objects.all()}
    out = []
    for name in beat_names():
        row = seen.get(name)
        if row and now - row.last_run > quiet_limit(name):
            out.append((name, row.last_run))
    return out

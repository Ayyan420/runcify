"""
docs/dev/05-deployment-engine-adapter.md: "Two deployments must never run
concurrently against the same Environment." Implemented as a row lock on
Environment.deploy_lock_acquired_at rather than a separate Redis lock, so
it's visible in the same transaction as the Deployment row being created.
"""

from contextlib import contextmanager
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

STALE_LOCK_AFTER = timedelta(minutes=30)  # a wedged deploy shouldn't lock an env forever


class EnvironmentLocked(Exception):
    pass


@contextmanager
def environment_deploy_lock(environment_id):
    from environments.models import Environment

    with transaction.atomic():
        env = Environment.objects.select_for_update().get(id=environment_id)
        now = timezone.now()
        if env.deploy_lock_acquired_at and (now - env.deploy_lock_acquired_at) < STALE_LOCK_AFTER:
            raise EnvironmentLocked(f"Environment {environment_id} has a deployment in progress")
        env.deploy_lock_acquired_at = now
        env.save(update_fields=["deploy_lock_acquired_at"])

    try:
        yield
    finally:
        Environment.objects.filter(id=environment_id).update(deploy_lock_acquired_at=None)

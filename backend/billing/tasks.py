"""
docs/dev/07-billing-state-machine.md: the nightly reconciliation job.
Runs via celery-beat. Every destructive step re-checks status immediately
before acting, per the "recheck status right before purging" rule -- a
payment that lands in the gap must win the race.
"""

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from audit.models import record
from billing.models import PricingRule, Subscription
from billing.providers.registry import get_provider
from branding.email_delivery import send_platform_email
from deployment_engine.adapter import get_engine
from notifications.models import Notification
from notifications.utils import notify_project

TRIAL_GRACE_PERIOD = timedelta(days=7)
SUSPENDED_GRACE_PERIOD = timedelta(days=14)  # longer than trial's -- see dev/07-billing-state-machine.md
TRIAL_REMINDER_DAYS = [14, 7, 3, 1]


@shared_task
def nightly_reconciliation():
    _expire_overdue_trials()
    _purge_expired_past_grace()
    _bill_extra_usage()
    _reminder_emails()


def _expire_overdue_trials():
    now = timezone.now()
    overdue = Subscription.objects.filter(status="trialing", trial_ends_at__lt=now)
    for sub in overdue:
        # Re-fetch right before acting -- a payment webhook may have landed
        # since the queryset was built.
        sub.refresh_from_db()
        if sub.status != "trialing":
            continue
        sub.status = "expired"
        sub.save(update_fields=["status"])
        record("subscription.expired", sub, reason="trial_ended")
        for env in sub.project.environments.all():
            get_engine().stop(env)
            env.status = "stopped"
            env.save(update_fields=["status"])


def _purge_expired_past_grace():
    now = timezone.now()
    cutoff = now - TRIAL_GRACE_PERIOD
    to_purge = Subscription.objects.filter(status="expired", trial_ends_at__lt=cutoff).select_related("project")
    for sub in to_purge:
        sub.refresh_from_db()
        if sub.status != "expired":
            continue  # a late payment saved it -- do not purge
        # In a real implementation, check the specific expiry timestamp
        # (not just "updated recently") before tearing anything down.
        for env in sub.project.environments.all():
            get_engine().delete(env)
            env.status = "deleting"
            env.save(update_fields=["status"])
        record("project.purged", sub.project, reason="trial_grace_elapsed")
        # NOTE per dev/07-billing-state-machine.md: the customer's GitHub
        # repository is NEVER deleted here -- only Runcify-owned resources.


def _rule_price(resource_type: str, stack: str) -> int:
    rule = (
        PricingRule.objects.filter(resource_type=resource_type, stack=stack, is_active=True).first()
        or PricingRule.objects.filter(resource_type=resource_type, stack="", is_active=True).first()
    )
    return rule.unit_price_monthly_cents if rule else 0


def _bill_extra_usage():
    """
    docs/dev/07-billing-state-machine.md / docs/dev/13-infrastructure-and-
    placement.md: a customer who creates staging environments, or storage/
    RAM add-ons, beyond their plan's included amount owes for the overage
    every billing period -- this is what actually charges for it, once per
    period, via a Stripe invoice item. Usage tracking itself
    (extra_staging_count etc.) happens where the usage is created, e.g.
    environments/views.py's ProjectStagingEnvironmentCreateView.
    """
    now = timezone.now()
    candidates = Subscription.objects.filter(status="active").exclude(provider_subscription_id="").select_related("plan")
    for sub in candidates:
        has_overage = sub.extra_staging_count or sub.extra_storage_gb or sub.extra_ram_gb
        if not has_overage:
            continue
        period_end = sub.current_period_end
        if sub.extra_usage_billed_through and (not period_end or sub.extra_usage_billed_through >= period_end):
            # Already billed, and either we don't yet know the next period
            # boundary or we haven't reached it -- bill again once
            # current_period_end is known and has actually moved past the
            # last stamp.
            continue

        stack = sub.plan.stack
        amount_cents = (
            sub.extra_staging_count * _rule_price("staging_environment", stack)
            + sub.extra_storage_gb * _rule_price("storage_gb", stack)
            + sub.extra_ram_gb * _rule_price("ram_gb", stack)
        )
        if amount_cents <= 0:
            continue

        try:
            provider = get_provider(sub.payment_provider or "stripe")
            provider.create_addon_invoice_item(
                sub,
                description=(
                    f"Extra usage beyond plan: {sub.extra_staging_count} staging, "
                    f"{sub.extra_storage_gb}GB storage, {sub.extra_ram_gb}GB RAM"
                ),
                amount_cents=amount_cents,
            )
            record("subscription.extra_usage_billed", sub, amount_cents=amount_cents)
        except Exception as exc:
            record("subscription.extra_usage_billing_failed", sub, error=str(exc))
            continue

        sub.extra_usage_billed_through = period_end or now
        sub.save(update_fields=["extra_usage_billed_through"])


def _reminder_emails():
    """
    docs/user/08-billing-and-trial.md: send at 14/7/3/1 days remaining on
    a trial. Was a literal `pass` -- customers on a trial got no warning
    before it expired and their environments were stopped (see
    _expire_overdue_trials above). Dedupes on "already sent a trial_ending
    Notification for this project today" rather than tracking a
    last-reminder-sent field, since this task already only runs once a
    night -- a second run the same day (e.g. a manual retrigger) must not
    re-send the same day's reminder.
    """
    now = timezone.now()
    today = now.date()
    trialing = Subscription.objects.filter(status="trialing", trial_ends_at__isnull=False).select_related(
        "project__workspace__owner", "project"
    )
    for sub in trialing:
        days_left = (sub.trial_ends_at.date() - today).days
        if days_left not in TRIAL_REMINDER_DAYS:
            continue
        if Notification.objects.filter(project=sub.project, kind="trial_ending", created_at__date=today).exists():
            continue
        plural = "" if days_left == 1 else "s"
        title = f"Your trial ends in {days_left} day{plural}"
        message = (
            f"{sub.project.name}'s trial ends on {sub.trial_ends_at:%b %d, %Y}. "
            "Add a payment method before then to keep it running without interruption."
        )
        notify_project(sub.project, "trial_ending", title, message, severity="critical" if days_left <= 3 else "warning")
        owner_email = sub.project.workspace.owner.email
        send_platform_email(owner_email, title, message)

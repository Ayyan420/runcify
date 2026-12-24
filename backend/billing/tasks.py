"""
docs/dev/07-billing-state-machine.md: the nightly reconciliation job.
Runs via celery-beat. Every destructive step re-checks status immediately
before acting, per the "recheck status right before purging" rule -- a
payment that lands in the gap must win the race.
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.contrib.auth import get_user_model
from django.utils import timezone

from audit.models import record
from billing.models import Subscription
from billing.providers.registry import card_provider_slug, get_provider
from branding.email_delivery import send_platform_email
from deployment_engine.adapter import get_engine
from notifications.models import Notification
from notifications.utils import notify_project

logger = logging.getLogger(__name__)


def _setting(name: str, default):
    from branding.models import PlatformConfig

    return getattr(PlatformConfig.objects.first(), name, default)


def trial_grace() -> timedelta:
    return timedelta(days=_setting("trial_grace_days", 7))


def suspend_after() -> timedelta:
    return timedelta(days=max(_setting("suspend_after_days", 14), 1))


def grace_after() -> timedelta:
    """The firm reminder comes halfway between the failed payment and the stop."""
    return suspend_after() / 2


def reminder_days() -> list[int]:
    days = [int(d) for d in str(_setting("reminder_days", "14,7,3,1")).split(",") if d.strip().isdigit()]
    return days or [3, 1]


def start_after_payment(sub: Subscription) -> None:
    """A project that was stopped, or never started, because nobody had paid: bring its apps up now that somebody has."""
    from django.db import transaction

    transaction.on_commit(lambda: redeploy_project_environments(sub))


NEEDS_START = ("awaiting_payment", "expired", "suspended", "cancelled")


@shared_task
def stop_charging(provider: str, provider_subscription_id: str) -> bool:
    """End a card subscription that must not be charged any more."""
    try:
        get_provider(provider).cancel_subscription(provider_subscription_id)
    except Exception:
        logger.exception("Could not cancel the %s subscription %s", provider, provider_subscription_id)
        return False
    return True


def stop_charging_later(provider: str, provider_subscription_id: str) -> None:
    from django.db import transaction

    def go():
        try:
            stop_charging.delay(provider, provider_subscription_id)
        except Exception:
            logger.exception("Could not queue the cancellation of %s", provider_subscription_id)

    if provider_subscription_id:
        transaction.on_commit(go)


def _stop_charging_deleted_projects():
    """The nightly safety net: a deleted project whose card subscription could not be ended when it was deleted. Staff hear about one that still cannot."""
    for sub in Subscription.objects.filter(project__deleted_at__isnull=False).exclude(provider_subscription_id="").exclude(status="cancelled").select_related("project"):
        if stop_charging(card_provider_slug(sub), sub.provider_subscription_id):
            sub.status = "cancelled"
            sub.save(update_fields=["status"])
        else:
            for address in get_user_model().objects.filter(is_staff=True, is_active=True).values_list("email", flat=True):
                send_platform_email(
                    address,
                    "Cancel a card subscription by hand",
                    f"{sub.project.name} was deleted, but {sub.provider_subscription_id} could not be ended, so the customer is still being charged. Cancel it in the payment provider's dashboard.",
                )


def stop_environments(sub: Subscription) -> None:
    engine = get_engine()
    for env in sub.project.environments.exclude(status="deleting"):
        try:
            engine.stop(env)
        except Exception:
            logger.exception("Could not stop environment %s", env.pk)
        env.status = "stopped"
        env.save(update_fields=["status"])
    if sub.project.server_requests.filter(status="ready").exists():
        from infrastructure.dedicated import tell_staff

        tell_staff(f"unpaid:{sub.pk}", f"{sub.project.name} is not paid any more, but its server still costs money", "Its apps are stopped and its data is kept on the server that was bought for it. Delete the project (Console, Projects) to stop paying for the server.")


def billing_addresses(project) -> list[str]:
    """The owner, and everyone with the Billing role: an accountant hears about a payment without getting any other access."""
    contacts = project.members.filter(role="billing_viewer", user__is_active=True).values_list("user__email", flat=True)
    return list(dict.fromkeys([project.workspace.owner.email, *contacts]))


@shared_task
def nightly_reconciliation():
    _expire_overdue_trials()
    _purge_expired_past_grace()
    _remove_never_paid()
    _stop_charging_deleted_projects()
    _escalate_past_due()
    _bill_extra_usage()
    _reminder_emails()
    from billing.manual import run_manual_lifecycle

    run_manual_lifecycle()
    from billing.custom_invoices import send_reminders

    send_reminders()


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
        stop_environments(sub)


def _purge_expired_past_grace():
    now = timezone.now()
    cutoff = now - trial_grace()
    to_purge = Subscription.objects.filter(status="expired", trial_ends_at__lt=cutoff).select_related("project")
    for sub in to_purge:
        sub.refresh_from_db()
        if sub.status != "expired":
            continue  # a late payment saved it -- do not purge
        # In a real implementation, check the specific expiry timestamp
        # (not just "updated recently") before tearing anything down.
        left = list(sub.project.environments.exclude(status="deleting"))
        if not left:
            continue  # done on an earlier night
        for env in left:
            get_engine().delete(env)
            env.status = "deleting"
            env.save(update_fields=["status"])
        record("project.purged", sub.project, reason="trial_grace_elapsed")
        # NOTE per dev/07-billing-state-machine.md: the customer's GitHub
        # repository is NEVER deleted here -- only Runcify-owned resources.


def _remove_never_paid():
    """A project on a plan without a trial that nobody paid for: remind 3 days and 1 day before, then remove it. Nothing ever ran, so there is no data."""
    days = _setting("unpaid_start_days", 7)
    if not days:
        return
    now = timezone.now()
    for sub in Subscription.objects.filter(status="awaiting_payment", project__deleted_at__isnull=True).select_related("project__workspace__owner"):
        left = days - (now - sub.created_at).days
        if left in (3, 1):
            title = f"Pay within {left} day{'' if left == 1 else 's'} to start {sub.project.name}"
            if not Notification.objects.filter(project=sub.project, title=title).exists():
                message = "It is waiting for its first payment. Without one it is removed. Open Billing to pay."
                notify_project(sub.project, "subscription_past_due", title, message, severity="warning")
                for address in billing_addresses(sub.project):
                    send_platform_email(address, title, message)
        sub.refresh_from_db()
        if left > 0 or sub.status != "awaiting_payment" or sub.manual_payments.filter(status="pending").exists():
            continue  # paid in the meantime, or a receipt is waiting for staff to look at it
        from projects.views import delete_project

        delete_project(sub.project, None, reason="never_paid")


def redeploy_project_environments(sub: Subscription, only=None):
    """
    Two real callers: billing/webhooks.py's _on_invoice_paid() (a
    subscription recovering from "suspended" had its environments really
    stopped by _escalate_past_due() below -- paying again must really
    start them back up, not just flip the Subscription row back to
    "active" and leave the customer's app dark), and billing/views.py's
    SubscriptionChangePlanView (a live plan upgrade/downgrade or add-on
    change only updated the Subscription row and Stripe -- the running
    container's actual CPU/memory limits, computed fresh from the plan at
    deploy time (deployment_engine/coolify_engine.py's _memory_limit/
    _cpu_limit), never changed until whenever the customer's next
    unrelated deploy happened to occur, which could be days or never).

    Redeploys each environment at its current branch HEAD, the same real
    commit-resolution EnvironmentDeployView uses for a manual Redeploy
    click. Best-effort per environment: one environment failing to
    redeploy (e.g. a transient GitHub API error) must never block the
    others, or block the billing change itself from completing.
    """
    from github_integration.client import GitHubIntegrationError, branch_head

    from environments.tasks import trigger_deployment

    dedicated = sub.plan.requires_dedicated_server
    if dedicated and only is None:
        from infrastructure.dedicated import ensure_server

        ensure_server(sub.project)  # it calls back here for the environments that wait for their server
    for env in sub.project.environments.exclude(status="deleting"):
        if (only is not None and env.pk not in only) or (dedicated and not env.server_id):
            continue
        commit_sha = "0" * 40
        gh = getattr(sub.project, "github_installation", None)
        if gh and not gh.installation_id.startswith("manual-"):
            try:
                commit_sha = branch_head(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, branch=env.branch)["sha"]
            except GitHubIntegrationError:
                pass
        try:
            trigger_deployment(env, commit_sha=commit_sha, triggered_by="manual")
        except Exception as exc:
            record("environment.resume_failed", env, error=str(exc))


def _escalate_past_due():
    """
    docs/dev/07-billing-state-machine.md's documented (but previously
    unimplemented) path: past_due -> grace -> suspended, both thresholds
    measured from Subscription.past_due_at (set the moment a payment first
    fails -- billing/webhooks.py's _on_payment_failed). Before this
    existed, nothing anywhere ever moved a subscription past "past_due" --
    a customer whose card failed kept full access forever regardless of
    how long they went unpaid, and the suspension period was defined but
    never referenced.

    Same "recheck immediately before acting" rule as _expire_overdue_trials:
    a payment may have succeeded (billing/webhooks.py's _on_invoice_paid,
    which resets status to "active") since the queryset was built.
    """
    now = timezone.now()

    to_grace = Subscription.objects.filter(status="past_due", past_due_at__lt=now - grace_after()).select_related("project")
    for sub in to_grace:
        sub.refresh_from_db()
        if sub.status != "past_due":
            continue  # a late payment already recovered it
        sub.status = "grace"
        sub.save(update_fields=["status"])
        record("subscription.entered_grace", sub)
        title = "Your payment is still past due"
        message = (
            f"{sub.project.name}'s subscription has an invoice that has been unpaid for a while. "
            "Update your payment method now -- continued non-payment will suspend this project."
        )
        notify_project(sub.project, "subscription_past_due", title, message, severity="critical")
        for address in billing_addresses(sub.project):
            send_platform_email(address, title, message)

    to_suspend = Subscription.objects.filter(status="grace", past_due_at__lt=now - suspend_after()).select_related("project")
    for sub in to_suspend:
        sub.refresh_from_db()
        if sub.status != "grace":
            continue  # a late payment already recovered it
        sub.status = "suspended"
        sub.save(update_fields=["status"])
        stop_environments(sub)
        record("subscription.suspended", sub, reason="payment_never_recovered")
        title = "Your project has been suspended"
        message = (
            f"{sub.project.name} has been suspended after {suspend_after().days} days of unpaid "
            "invoices. Your data and backups are untouched -- update your payment method to bring it back online."
        )
        notify_project(sub.project, "subscription_expired", title, message, severity="critical")
        for address in billing_addresses(sub.project):
            send_platform_email(address, title, message)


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
    for sub in Subscription.objects.filter(status="active").exclude(provider_subscription_id="").select_related("plan", "project"):
        bill_extras(sub)


def bill_extras(sub) -> None:
    """Puts this period's extras (add-ons and region) on the card customer's next invoice, once per period."""
    from billing.pricing import extras_cents

    period_end = sub.current_period_end
    if sub.extra_usage_billed_through and (not period_end or sub.extra_usage_billed_through >= period_end):
        return  # billed already; again once the period has moved on
    amount_cents = extras_cents(sub)
    if not amount_cents:
        return
    try:
        get_provider(card_provider_slug(sub)).create_addon_invoice_item(
            sub,
            description=f"On top of the plan: {sub.extra_staging_count} staging, {sub.extra_storage_gb}GB storage, {sub.extra_ram_gb}GB RAM, region",
            amount_cents=amount_cents,
        )
        record("subscription.extra_usage_billed", sub, amount_cents=amount_cents)
    except Exception as exc:
        record("subscription.extra_usage_billing_failed", sub, error=str(exc))
        return
    sub.extra_usage_billed_through = period_end or timezone.now()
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
    reminders = reminder_days()
    for sub in trialing:
        days_left = (sub.trial_ends_at.date() - today).days
        if days_left not in reminders:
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
        for address in billing_addresses(sub.project):
            send_platform_email(address, title, message)

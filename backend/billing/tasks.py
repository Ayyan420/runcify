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


NEEDS_START = ("awaiting_payment", "expired", "suspended")


def billing_addresses(project) -> list[str]:
    """The owner, and everyone with the Billing role: an accountant hears about a payment without getting any other access."""
    contacts = project.members.filter(role="billing_viewer", user__is_active=True).values_list("user__email", flat=True)
    return list(dict.fromkeys([project.workspace.owner.email, *contacts]))


@shared_task
def nightly_reconciliation():
    _expire_overdue_trials()
    _purge_expired_past_grace()
    _remove_never_paid()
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
        for env in sub.project.environments.all():
            get_engine().stop(env)
            env.status = "stopped"
            env.save(update_fields=["status"])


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


def redeploy_project_environments(sub: Subscription):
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

    for env in sub.project.environments.exclude(status="deleting"):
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
        engine = get_engine()
        for env in sub.project.environments.exclude(status="deleting"):
            try:
                engine.stop(env)
            except Exception:
                pass
            env.status = "stopped"
            env.save(update_fields=["status"])
        record("subscription.suspended", sub, reason="payment_never_recovered")
        title = "Your project has been suspended"
        message = (
            f"{sub.project.name} has been suspended after {suspend_after().days} days of unpaid "
            "invoices. Your data and backups are untouched -- update your payment method to bring it back online."
        )
        notify_project(sub.project, "subscription_expired", title, message, severity="critical")
        for address in billing_addresses(sub.project):
            send_platform_email(address, title, message)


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

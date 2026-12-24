"""Bank-transfer payments: quoting, receipt checks, approval, and the renewal lifecycle."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from audit.models import record
from billing.models import Invoice, ManualPayment, Subscription
from notifications.utils import notify_project

MONTH_CHOICES = (1, 3, 6, 12)
MAX_RECEIPT_BYTES = 5 * 1024 * 1024
DAYS_PER_MONTH = 30


class ManualPaymentError(ValueError):
    pass


def quote_cents(subscription: Subscription, months: int) -> int:
    if months not in MONTH_CHOICES:
        raise ManualPaymentError(f"Choose {', '.join(map(str, MONTH_CHOICES))} months.")
    from billing.pricing import total_cents

    return total_cents(subscription, annual=True) if months == 12 else total_cents(subscription, annual=False) * months


def check_receipt(upload) -> None:
    """Accepts JPEG, PNG, WebP or PDF up to 5 MB, judged by the file's own bytes, not its name."""
    if upload.size > MAX_RECEIPT_BYTES:
        raise ManualPaymentError("The receipt must be 5 MB or smaller.")
    head = upload.read(16)
    upload.seek(0)
    ok = head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"%PDF-")) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
    if not ok:
        raise ManualPaymentError("The receipt must be a JPEG, PNG, WebP or PDF file.")


def can_pay_manually(subscription: Subscription) -> bool:
    # A live card subscription renews through Stripe; mixing the two would double charge.
    return not subscription.provider_subscription_id and subscription.status != "cancelled"


@transaction.atomic
def approve(payment: ManualPayment, reviewer) -> None:
    payment = ManualPayment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != "pending":
        raise ManualPaymentError(f"This payment is already {payment.status}.")
    sub = Subscription.objects.select_for_update().select_related("project").get(pk=payment.subscription_id)
    if not can_pay_manually(sub):  # a card subscription may have been started since the receipt came in
        raise ManualPaymentError("This project is now billed by card, so approving a bank transfer would charge twice. Reject it or ask the customer to cancel the card subscription.")
    now = timezone.now()
    base = sub.current_period_end if sub.status == "active" and sub.current_period_end and sub.current_period_end > now else now
    from billing.tasks import NEEDS_START, start_after_payment

    needs_start = sub.status in NEEDS_START
    sub.current_period_end = base + timedelta(days=DAYS_PER_MONTH * payment.months)
    sub.status, sub.past_due_at, sub.payment_provider = "active", None, "manual"
    sub.save(update_fields=["current_period_end", "status", "past_due_at", "payment_provider"])
    Invoice.objects.create(subscription=sub, amount_cents=payment.amount_cents, status="paid", provider_invoice_id=f"manual:{payment.id}")
    payment.status, payment.reviewed_by, payment.reviewed_at = "approved", reviewer, now
    payment.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    record("manual_payment.approved", payment, actor=reviewer, project=str(sub.project_id))
    notify_project(sub.project, "payment_received", "Payment received",
                   f"Your bank transfer was approved. {sub.project.name} is paid until {sub.current_period_end:%d %b %Y}.", severity="info")
    if needs_start:
        start_after_payment(sub)


def reject(payment: ManualPayment, reviewer, note: str) -> None:
    if payment.status != "pending":
        raise ManualPaymentError(f"This payment is already {payment.status}.")
    payment.status, payment.reviewer_note, payment.reviewed_by, payment.reviewed_at = "rejected", note[:300], reviewer, timezone.now()
    payment.save(update_fields=["status", "reviewer_note", "reviewed_by", "reviewed_at"])
    record("manual_payment.rejected", payment, actor=reviewer)
    notify_project(payment.subscription.project, "payment_rejected", "Bank transfer not accepted", note or "Contact support for details.", severity="warning")


def run_manual_lifecycle() -> None:
    """
    Nightly. Manually paid subscriptions have no Stripe renewal, so: remind 5 and 1 days
    before the paid period ends, and when it passes, move to past_due, after which the
    existing grace and suspension rules take over (billing.tasks._escalate_past_due).
    """
    now = timezone.now()
    subs = Subscription.objects.filter(status="active", payment_provider="manual", current_period_end__isnull=False).select_related("project")
    for sub in subs:
        left = (sub.current_period_end.date() - now.date()).days
        if sub.current_period_end <= now:
            sub.status, sub.past_due_at = "past_due", now
            sub.save(update_fields=["status", "past_due_at"])
            record("subscription.manual_period_ended", sub)
            notify_project(sub.project, "subscription_past_due", "Your paid period has ended",
                           "Send a new bank transfer to keep this project running.", severity="critical")
        elif left in (5, 1):
            from notifications.models import Notification

            title = f"Your payment period ends in {left} day{'s' if left != 1 else ''}"
            if not Notification.objects.filter(project=sub.project, title=title, created_at__date=now.date()).exists():
                notify_project(sub.project, "trial_ending", title, "Send a new bank transfer before then to avoid interruption.", severity="warning")

"""Invoices written by staff (see billing.models.CustomInvoice).

Staff add lines in the admin and save; the total and number are worked out here, the customer is emailed, reminded before the due date
and when it is overdue (each reminder once), and gets a receipt PDF when staff mark it paid."""
import logging
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from billing.models import CustomInvoice

logger = logging.getLogger("runcify.billing")
OVERDUE_DAYS = (1, 7, 14, 30)
MAX_TOTAL_CENTS = 100_000_000  # 1,000,000.00


def money(cents: int, currency: str) -> str:
    return f"{cents / 100:,.2f} {currency}"


def currency() -> str:
    from branding.models import PlatformConfig

    p = PlatformConfig.objects.first()
    return (p.currency_code if p else "USD") or "USD"


def next_number(now=None) -> str:
    now = now or timezone.now()
    prefix = f"CINV-{now:%Y%m%d}-"
    return f"{prefix}{CustomInvoice.objects.filter(number__startswith=prefix).count() + 1:03d}"


def owner_email(inv: CustomInvoice) -> str:
    return inv.workspace.owner.email


def link() -> str:
    return f"{(settings.FRONTEND_URL or '').rstrip('/')}/settings"


def finalize(inv: CustomInvoice, staff=None) -> None:
    """Called after the lines are saved: number, currency, total. Safe to call again (a pending invoice's total follows its lines)."""
    total = sum(line.amount_cents for line in inv.lines.all())
    if total <= 0 or total >= MAX_TOTAL_CENTS:
        raise ValueError("The invoice total must be above 0 and below 1,000,000.")
    changed = []
    if staff is not None and inv.issued_by_id is None:
        inv.issued_by = staff
        changed.append("issued_by")
    if inv.status == "pending" and inv.amount_cents != total:
        inv.amount_cents = total
        changed.append("amount_cents")
    if changed:
        inv.save(update_fields=changed)


def _email(inv, subject, body, pdf=None):
    from branding.email_delivery import send_platform_email

    try:
        attachments = []
        if pdf:
            try:
                from billing.pdf import custom_invoice_pdf

                attachments = [(f"{inv.number.replace('CINV-', 'RCT-', 1) if pdf == 'receipt' else inv.number}.pdf", custom_invoice_pdf(inv, receipt=pdf == "receipt"), "application/pdf")]
            except Exception:  # noqa: BLE001  (no PDF is better than no email)
                logger.exception("could not build the PDF for %s", inv.number)
        return send_platform_email(owner_email(inv), subject, body, attachments)
    except Exception:  # noqa: BLE001  (an email problem must not undo an invoice)
        logger.exception("invoice email failed for %s", inv.number)
        return False


def _bell(inv, title, message, severity="info"):
    if inv.project_id:
        from notifications.utils import notify_project

        notify_project(inv.project, "operator_message", title, message, severity)


def send(inv: CustomInvoice, why: str = "issued") -> None:
    due = f"\nDue: {inv.due_date:%d %b %Y}" if inv.due_date else ""
    subject = {"issued": f"Invoice {inv.number}: {money(inv.amount_cents, inv.currency)}", "reminder": f"Reminder: invoice {inv.number} is due soon", "overdue": f"Overdue: invoice {inv.number}"}.get(why, f"Invoice {inv.number}")
    body = (f"{inv.title}\nInvoice {inv.number}\nAmount: {money(inv.amount_cents, inv.currency)}{due}\n\n{inv.note}\n\n"
            f"The invoice is attached as a PDF. The payment details are in Settings > Billing: {link()}")
    _email(inv, subject, body, pdf="invoice")
    _bell(inv, subject, f"{inv.title}: {money(inv.amount_cents, inv.currency)}", "warning" if why == "overdue" else "info")
    inv.sent_at = timezone.now()
    inv.save(update_fields=["sent_at"])


def issue_if_new(inv: CustomInvoice, staff) -> None:
    """After the first save with lines: finish it and (when ticked) email the customer. Only ever sends once."""
    with transaction.atomic():
        finalize(inv, staff)
    if inv.send_to_customer and not inv.sent_at and inv.status == "pending":
        send(inv, "issued")


def mark_paid(inv: CustomInvoice, staff=None) -> bool:
    if inv.status != "pending":
        return False
    inv.status, inv.paid_at = "paid", timezone.now()
    inv.save(update_fields=["status", "paid_at"])
    _email(inv, f"Payment received for invoice {inv.number}", f"Thank you. We received {money(inv.amount_cents, inv.currency)} for {inv.title}.\nYour receipt is attached, and also in Settings > Billing: {link()}", pdf="receipt")
    _bell(inv, f"Payment received: {inv.number}", f"{money(inv.amount_cents, inv.currency)} for {inv.title}.")
    return True


def void(inv: CustomInvoice) -> bool:
    if inv.status != "pending":
        return False
    inv.status = "void"
    inv.save(update_fields=["status"])
    return True


def send_reminders(today: date | None = None) -> int:
    """Beat task: one reminder 3 days before the due date, then one at each of 1, 7, 14 and 30 days overdue."""
    today = today or date.today()
    sent = 0
    for inv in CustomInvoice.objects.filter(status="pending", due_date__isnull=False).select_related("workspace__owner", "project"):
        late = (today - inv.due_date).days
        if late < 0:
            if -late <= 3 and inv.reminders_sent == 0:
                send(inv, "reminder")
                inv.reminders_sent = 1
            else:
                continue
        else:
            step = sum(1 for d in OVERDUE_DAYS if late >= d)
            if step and inv.reminders_sent < 1 + step:
                send(inv, "overdue")
                inv.reminders_sent = 1 + step
            else:
                continue
        inv.save(update_fields=["reminders_sent"])
        sent += 1
    return sent

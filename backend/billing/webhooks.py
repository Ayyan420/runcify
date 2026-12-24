"""
docs/dev/04-api-reference.md: POST /webhooks/<provider>/ -- verified via
that provider's own signature scheme, idempotent on event ID per
docs/dev/07-billing-state-machine.md. "Payment webhooks are authoritative
... never change status from a browser redirect."

Adding a second processor (docs/dev/14-payment-providers.md) means adding
its slug to billing/providers/registry.py -- this view and the state-
transition logic below stay unchanged, since both operate on the
normalized ProviderEvent shape, not a Stripe-specific payload.
"""

import logging

from django.db import transaction
from django.utils import timezone
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from billing.models import Invoice, ProcessedWebhookEvent, Subscription
from billing.providers.base import ProviderEvent
from branding.email_delivery import send_platform_email
from notifications.utils import notify_project
from billing.providers.registry import get_provider
from billing.tasks import billing_addresses, stop_charging_later, stop_environments

logger = logging.getLogger(__name__)


class PaymentWebhookView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request, provider):
        try:
            provider_impl = get_provider(provider)
        except ValueError:
            return Response({"error": {"code": "unknown_provider", "message": ""}}, status=404)

        try:
            event = provider_impl.verify_webhook(request.body, dict(request.headers))
        except Exception:
            # docs/dev/07-billing-state-machine.md: a bad signature and a
            # misconfigured secret / library error look identical to the
            # caller (never leak which one to an unauthenticated request),
            # but they must NOT look identical to us -- log the real cause
            # server-side or a real misconfiguration is undiagnosable.
            logger.exception("Payment webhook verification failed for provider=%s", provider)
            return Response({"error": {"code": "invalid_signature", "message": ""}}, status=400)

        try:
            # All or nothing: when applying it fails, the "seen" mark goes too, so the provider's next try is not taken for a duplicate.
            with transaction.atomic():
                return self._apply(provider, event)
        except Exception:
            logger.exception("Payment event %s could not be applied", event.event_id)
            return Response({"error": {"code": "not_applied", "message": "Send it again."}}, status=500)

    def _apply(self, provider, event):
        # Idempotency guard -- providers retry delivery.
        _, created = ProcessedWebhookEvent.objects.get_or_create(
            event_key=f"{provider}:{event.event_id}"
        )
        if not created:
            return Response({"already_processed": True}, status=200)

        if event.client_reference_id.startswith("invoice:"):
            if event.event_type == "checkout_completed":
                self._on_custom_invoice_paid(event)
            return Response({"received": True}, status=200)

        subscription = Subscription.objects.filter(
            payment_provider=provider, provider_subscription_id=event.provider_subscription_id
        ).first()

        if not subscription and event.event_type == "checkout_completed" and event.client_reference_id:
            # The very first checkout for a subscription (or a plan-change
            # checkout for one that isn't live-billed yet, see
            # SubscriptionChangePlanView) can't match on
            # provider_subscription_id -- it's empty locally until now.
            # billing/providers/stripe_provider.py sets client_reference_id
            # to the local Subscription.id when creating the session.
            # Not filtered by payment_provider: the last period may have been paid by bank transfer.
            subscription = Subscription.objects.filter(id=event.client_reference_id).first()
            if subscription and subscription.project.deleted_at:  # paid from a page that was still open when the project was deleted
                stop_charging_later(provider, event.provider_subscription_id)
                self._tell_staff("A deleted project was paid for", f"{subscription.project.name} was deleted before its card payment came in. The subscription is being cancelled. Refund the payment in the payment provider's dashboard.")
                return Response({"received": True}, status=200)
            if subscription:
                if subscription.provider_subscription_id:  # paid again with a new one: the old one must not be charged as well
                    stop_charging_later(provider, subscription.provider_subscription_id)
                subscription.payment_provider = provider
                subscription.provider_subscription_id = event.provider_subscription_id
                subscription.provider_customer_id = event.provider_customer_id or subscription.provider_customer_id
                subscription.save(update_fields=["payment_provider", "provider_subscription_id", "provider_customer_id"])

        if subscription:
            handler = {
                "checkout_completed": self._on_checkout_completed,
                "invoice_paid": self._on_invoice_paid,
                "payment_failed": self._on_payment_failed,
                "subscription_deleted": self._on_subscription_deleted,
            }.get(event.event_type)
            if handler:
                handler(subscription, event)

        return Response({"received": True}, status=200)

    def _tell_staff(self, subject, body):
        from branding.alerts import alert_operator

        transaction.on_commit(lambda: alert_operator(subject, body))

    def _on_custom_invoice_paid(self, event: ProviderEvent):
        from billing import custom_invoices
        from billing.models import CustomInvoice

        inv = CustomInvoice.objects.select_for_update().filter(pk=event.client_reference_id.removeprefix("invoice:")).first()
        if inv and custom_invoices.mark_paid(inv):
            self._tell_staff(f"Invoice {inv.number} was paid by card", f"{custom_invoices.money(inv.amount_cents, inv.currency)} for {inv.title}.")
        else:
            self._tell_staff("A card payment needs a refund", f"Invoice {inv.number if inv else event.client_reference_id} was paid by card, but it was already paid or cancelled. Refund it in the payment provider's dashboard.")

    def _on_checkout_completed(self, sub: Subscription, event: ProviderEvent):
        update_fields = ["status", "past_due_at"]
        from billing.tasks import NEEDS_START, start_after_payment

        if sub.status in NEEDS_START or sub.pending_plan_id:  # a new plan has other limits, or its own server
            start_after_payment(sub)
        sub.status, sub.past_due_at = "active", None
        # docs/dev/07-billing-state-machine.md: a plan change requested
        # while unbilled (billing/views.py's SubscriptionChangePlanView)
        # only actually takes effect here, once payment for it is
        # confirmed -- never at request time.
        if sub.pending_plan_id:
            sub.plan = sub.pending_plan
            if sub.pending_billing_period:
                sub.billing_period = sub.pending_billing_period
            sub.pending_plan = None
            sub.pending_billing_period = ""
            update_fields += ["plan", "billing_period", "pending_plan", "pending_billing_period"]
        try:  # the first invoice may have arrived before this message, when it could not be matched yet
            sub.current_period_end = get_provider(sub.payment_provider).paid_until(sub) or sub.current_period_end
            update_fields.append("current_period_end")
        except Exception:
            logger.warning("Could not read the paid period of subscription %s; the next invoice sets it", sub.pk)
        sub.save(update_fields=update_fields)

    def _on_invoice_paid(self, sub: Subscription, event: ProviderEvent):
        from billing.tasks import NEEDS_START, start_after_payment

        if event.period_end and (not sub.current_period_end or event.period_end > sub.current_period_end):
            sub.current_period_end = event.period_end
            sub.save(update_fields=["current_period_end"])
        if sub.status in ("past_due", "grace", "trialing", *NEEDS_START):
            needs_start = sub.status in NEEDS_START
            sub.status = "active"
            sub.past_due_at = None
            sub.save(update_fields=["status", "past_due_at"])
            if needs_start:
                start_after_payment(sub)
        # docs/dev/14-payment-providers.md: this is what populates the
        # customer-visible billing history -- GET /billing/invoices/.
        Invoice.objects.create(
            subscription=sub, amount_cents=event.amount_cents, status="paid",
            provider_invoice_id=event.event_id,
        )

    def _on_payment_failed(self, sub: Subscription, event: ProviderEvent):
        if sub.status == "active":
            sub.status = "past_due"
            sub.past_due_at = timezone.now()
            sub.save(update_fields=["status", "past_due_at"])
            # docs/dev/07-billing-state-machine.md: further escalation
            # (past_due -> grace -> suspended) happens in the nightly
            # reconciliation job -- billing/tasks.py's _escalate_past_due(),
            # anchored on past_due_at set just above.
            notify_project(
                sub.project, "subscription_past_due",
                "Payment failed",
                "Your most recent payment failed. Update your payment method to avoid service interruption.",
                severity="critical",
            )
        Invoice.objects.create(
            subscription=sub, amount_cents=event.amount_cents, status="failed",
            provider_invoice_id=event.event_id,
        )

    def _on_subscription_deleted(self, sub: Subscription, event: ProviderEvent):
        sub.status, sub.provider_subscription_id = "cancelled", ""  # it no longer exists there, so a card or a bank transfer can start a new period
        sub.save(update_fields=["status", "provider_subscription_id"])
        if sub.project.deleted_at:
            return
        transaction.on_commit(lambda: stop_environments(sub))  # nobody pays for it any more; its data is kept
        title, message = "Your subscription has ended", f"{sub.project.name} is stopped because its card subscription ended. Your data is kept. Open Billing and pay to start it again."
        notify_project(sub.project, "subscription_expired", title, message, severity="critical")
        for address in billing_addresses(sub.project):
            send_platform_email(address, title, message)

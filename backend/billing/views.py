from django.db.models import Q
from django.conf import settings
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from billing.models import Invoice, Plan, Subscription
from billing.providers.registry import get_provider
from billing.serializers import ChangePlanSerializer, InvoiceSerializer, PlanSerializer


def _billing_role(user, project):
    if user.is_superuser or project.workspace.owner_id == user.id:
        return "owner"
    member = project.members.filter(user=user).first()
    return member.role if member else None


class PlanListView(generics.ListAPIView):
    """
    docs/user/03-deploying-a-project.md: "Choose your plan" needs a real
    catalog to render, filterable by stack via ?stack=. Public (AllowAny),
    not IsAuthenticated -- plan name/price/specs are exactly the
    information a marketing homepage needs to show pricing to a visitor
    who hasn't signed up yet, same as any real SaaS pricing page. Nothing
    here is customer- or account-specific.
    """

    permission_classes = [permissions.AllowAny]
    serializer_class = PlanSerializer

    def get_queryset(self):
        qs = Plan.objects.filter(is_active=True)
        stack = self.request.query_params.get("stack")
        if stack:
            qs = qs.filter(Q(stack=stack) | Q(stack="any"))
        return qs


class InvoiceListView(generics.ListAPIView):
    """
    GET /billing/invoices/ -- the customer's billing/payment history across
    every project in their workspace(s). Populated by payment webhooks, see
    billing/webhooks.py.
    """

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = InvoiceSerializer

    def get_queryset(self):
        return Invoice.objects.for_user(self.request.user).select_related("subscription__project")


class SubscriptionCheckoutView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, subscription_id):
        subscription = generics.get_object_or_404(
            Subscription.objects.for_user(request.user).select_related("plan", "project"),
            id=subscription_id,
        )
        provider_slug = subscription.payment_provider or "stripe"
        try:
            provider = get_provider(provider_slug)
            session = provider.create_checkout_session(
                subscription,
                success_url=f"{settings.FRONTEND_URL}/projects/{subscription.project.id}?checkout=success",
                cancel_url=f"{settings.FRONTEND_URL}/projects/{subscription.project.id}?checkout=cancelled",
            )
        except Exception as exc:
            return Response(
                {"error": {"code": "checkout_not_configured", "message": str(exc)}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"checkout_url": session.checkout_url, "provider_session_id": session.provider_session_id})


class SubscriptionChangePlanView(APIView):
    """
    PATCH /billing/subscriptions/{id}/change-plan/ -- self-service plan
    upgrade/downgrade, docs/user/03-deploying-a-project.md. Server-side
    validates the new plan against the project's stack minimum the same
    way project creation does (Plan.meets_minimum_for) -- never trust a
    plan_id the frontend only filtered client-side.

    A subscription with a live, actively-billed Stripe subscription swaps
    immediately and lets Stripe prorate the difference -- that customer is
    already paying, so this is just changing what they're paying for.

    Anything else (trialing, never billed, expired, cancelled) must NOT
    get a plan change for free: the requested plan is staged on
    `pending_plan`/`pending_billing_period` and the response hands back a
    checkout URL. The change only actually applies once payment for that
    plan completes -- billing/webhooks.py's checkout_completed handler
    reads pending_plan and applies it there, never here.
    """

    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, subscription_id):
        subscription = generics.get_object_or_404(
            Subscription.objects.for_user(request.user).select_related("plan", "project__workspace"),
            id=subscription_id,
        )
        if _billing_role(request.user, subscription.project) not in ["owner", "admin"]:
            return Response(
                {"error": {"code": "forbidden", "message": "Only owners/admins can change the plan."}}, status=403
            )

        serializer = ChangePlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_plan = generics.get_object_or_404(Plan, id=serializer.validated_data["plan_id"], is_active=True)

        if new_plan.stack not in ["any", subscription.project.stack]:
            return Response(
                {"error": {"code": "stack_mismatch", "message": f"'{new_plan.name}' is not available for this project's stack."}},
                status=400,
            )
        if not new_plan.meets_minimum_for(subscription.project.stack):
            return Response(
                {"error": {"code": "plan_below_minimum", "message": "This plan does not meet the minimum resources required for this stack."}},
                status=400,
            )

        billing_period = serializer.validated_data.get("billing_period", subscription.billing_period)
        is_live_billed = bool(subscription.provider_subscription_id) and subscription.status in [
            "active", "past_due", "grace", "suspended",
        ]

        if is_live_billed:
            old_plan_name = subscription.plan.name
            try:
                provider = get_provider(subscription.payment_provider or "stripe")
                subscription.billing_period = billing_period
                provider.change_subscription_plan(subscription, new_plan)
            except Exception as exc:
                return Response(
                    {"error": {"code": "plan_change_failed", "message": str(exc)}},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            subscription.plan = new_plan
            subscription.save(update_fields=["plan", "billing_period"])
            record(
                "subscription.plan_changed", subscription, actor=request.user,
                from_plan=old_plan_name, to_plan=new_plan.name,
            )
            return Response({"changed": True, "checkout_required": False, "plan_id": str(new_plan.id), "plan_name": new_plan.name})

        subscription.pending_plan = new_plan
        subscription.pending_billing_period = billing_period
        subscription.save(update_fields=["pending_plan", "pending_billing_period"])
        try:
            provider = get_provider(subscription.payment_provider or "stripe")
            session = provider.create_checkout_session(
                subscription,
                success_url=f"{settings.FRONTEND_URL}/projects/{subscription.project.id}?checkout=success",
                cancel_url=f"{settings.FRONTEND_URL}/projects/{subscription.project.id}?checkout=cancelled",
            )
        except Exception as exc:
            return Response(
                {"error": {"code": "checkout_not_configured", "message": str(exc)}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        record(
            "subscription.plan_change_checkout_started", subscription, actor=request.user,
            from_plan=subscription.plan.name, to_plan=new_plan.name,
        )
        return Response(
            {"changed": False, "checkout_required": True, "checkout_url": session.checkout_url, "plan_id": str(new_plan.id), "plan_name": new_plan.name}
        )

import logging
from django.db.models import Q
from django.conf import settings
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from projects.roles import ADMIN_ROLES
from billing.models import Invoice, Plan, Subscription
from billing.providers.registry import card_provider_slug, get_provider
from billing.serializers import AddOnUpdateSerializer, ChangePlanSerializer, InvoiceSerializer, PlanSerializer
from infrastructure import dedicated
from infrastructure.models import min_free_disk_percent

logger = logging.getLogger(__name__)


def _billing_role(user, project):
    if user.is_superuser or project.workspace.owner_id == user.id:
        return "owner"
    member = project.members.filter(user=user).first()
    return member.role if member else None


def _production_environment(project):
    return project.environments.filter(kind="production").select_related("server").first()


class StorageUsageUnavailable(Exception):
    pass


def _current_disk_usage_gb(environment) -> float:
    """
    Real current disk usage for `environment`'s production container, via
    the same cAdvisor/Prometheus metric (container_fs_usage_bytes) the
    Monitor tab already shows -- used to stop a storage downgrade from
    shrinking a project's effective quota below what it's actually using
    right now, which would otherwise silently start failing writes the
    moment the (still unenforced -- see docs/dev/10-operations-runbook.md)
    real disk quota work lands. Fails closed: if usage can't be verified,
    the caller must not allow the downgrade through blind.
    """
    from deployment_engine.adapter import get_engine

    try:
        return get_engine().get_metrics(environment).disk_used_gb
    except (NotImplementedError, RuntimeError) as exc:
        raise StorageUsageUnavailable(str(exc)) from exc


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
        if not self.request.user.is_staff:
            qs = qs.filter(staff_only=False)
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


class _InvoicePdfView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    receipt = False

    def get(self, request, invoice_id):
        from django.http import HttpResponse

        from billing import pdf

        # for_user() scopes to the requester's own workspaces, so another customer's id is a 404.
        invoice = generics.get_object_or_404(
            Invoice.objects.for_user(request.user).select_related("subscription__plan", "subscription__project__workspace__owner"),
            id=invoice_id,
        )
        if self.receipt:
            if invoice.status != "paid":
                return Response({"error": {"code": "not_paid", "message": "A receipt exists only for a paid invoice."}}, status=409)
            data, name = pdf.receipt_pdf(invoice), f"receipt-{pdf.receipt_number(invoice)}.pdf"
        else:
            data, name = pdf.invoice_pdf(invoice), f"invoice-{pdf.invoice_number(invoice)}.pdf"
        response = HttpResponse(data, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class InvoicePdfView(_InvoicePdfView):
    """GET /billing/invoices/<id>/pdf/"""


class ReceiptPdfView(_InvoicePdfView):
    """GET /billing/invoices/<id>/receipt/ -- paid invoices only."""

    receipt = True


class SubscriptionCheckoutView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, subscription_id):
        subscription = generics.get_object_or_404(
            Subscription.objects.for_user(request.user).select_related("plan", "project"),
            id=subscription_id,
        )
        if subscription.status == "active" and subscription.provider_subscription_id:
            return Response({"error": {"code": "already_paid", "message": "This project is already paid by card. Change its plan instead: a second checkout would charge you twice."}}, status=409)
        provider_slug = card_provider_slug(subscription)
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


def _project_region(project):
    from environments.views import _project_region as region

    return region(project)


def _no_dedicated_server(plan):
    return Response({"error": {"code": "no_dedicated_server", "message": f"'{plan.name}' runs on its own server, and there is none ready for this project yet. Contact support."}}, status=409)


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
        if _billing_role(request.user, subscription.project) not in ADMIN_ROLES:
            return Response(
                {"error": {"code": "forbidden", "message": "Only owners/admins can change the plan."}}, status=403
            )

        serializer = ChangePlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_plan = generics.get_object_or_404(Plan, id=serializer.validated_data["plan_id"])
        own = new_plan.pk == subscription.plan_id  # a private or retired plan stays open to the customer who is on it, for example to pay yearly
        if not own and not (new_plan.is_active and (request.user.is_staff or not new_plan.staff_only)):
            return Response({"error": {"code": "not_found", "message": "This plan is not available."}}, status=404)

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
            old_plan = subscription.plan
            old_plan_name = old_plan.name
            production = _production_environment(subscription.project)

            # Extra RAM/storage add-ons carry over unchanged across a plan
            # switch (nothing here resets them) -- so the resource total
            # that actually matters is the new plan's base spec plus
            # whatever add-on is already active, not the plan's bare number.
            old_ram_mb = old_plan.production_ram_mb + subscription.extra_ram_gb * 1024
            new_ram_mb = new_plan.production_ram_mb + subscription.extra_ram_gb * 1024
            ram_increase_mb = max(0, new_ram_mb - old_ram_mb)

            old_storage_gb = old_plan.storage_gb + subscription.extra_storage_gb
            new_storage_gb = new_plan.storage_gb + subscription.extra_storage_gb

            if ram_increase_mb and (not production or not production.server):
                return Response(
                    {"error": {"code": "no_server", "message": "This project has no production server to add RAM to yet."}}, status=409
                )
            if ram_increase_mb and production.server.free_ram_mb() < ram_increase_mb:
                return Response(
                    {
                        "error": {
                            "code": "insufficient_capacity",
                            "message": f"The server this project runs on doesn't have {ram_increase_mb / 1024:.1f}GB of free RAM available right now. An operator needs to add capacity first.",
                        }
                    },
                    status=409,
                )

            storage_increase_gb = max(0, new_storage_gb - old_storage_gb)
            if storage_increase_gb and (not production or not production.server):
                return Response(
                    {"error": {"code": "no_server", "message": "This project has no production server to add storage to yet."}}, status=409
                )
            if storage_increase_gb and production.server.available_disk_gb(min_free_disk_percent()) < storage_increase_gb:
                return Response(
                    {
                        "error": {
                            "code": "insufficient_capacity",
                            "message": f"The server this project runs on doesn't have {storage_increase_gb}GB of free disk available right now. An operator needs to add capacity first.",
                        }
                    },
                    status=409,
                )

            if new_storage_gb < old_storage_gb and production:
                try:
                    used_gb = _current_disk_usage_gb(production)
                except StorageUsageUnavailable:
                    return Response(
                        {"error": {"code": "usage_unavailable", "message": "Could not verify current disk usage right now -- try again shortly."}},
                        status=503,
                    )
                if used_gb > new_storage_gb:
                    return Response(
                        {
                            "error": {
                                "code": "downgrade_below_usage",
                                "message": (
                                    f"'{new_plan.name}' only includes {new_storage_gb}GB of storage, but this project is already "
                                    f"using {used_gb:.1f}GB. Free up space first, or choose a plan with more storage."
                                ),
                            }
                        },
                        status=409,
                    )

            # A plan newly requiring a dedicated server used to change
            # nothing about where this project's environments actually
            # ran -- deployment_engine/placement.py only ever consulted
            # dedicated-server assignment at first deploy, never on a
            # later upgrade. A customer could pay dedicated-tier pricing
            # forever while quietly still running on shared hosting.
            dedicated_server = None
            needs_dedicated_migration = False
            if new_plan.requires_dedicated_server:
                dedicated_server = dedicated.server_for(subscription.project.workspace, subscription.project)
                if not dedicated_server:
                    if subscription.status != "active":
                        return Response({"error": {"code": "pay_first", "message": "Pay the open invoice first. Then you can change to a plan with its own server."}}, status=409)
                    if not dedicated.sellable_region(new_plan, _project_region(subscription.project)):
                        return _no_dedicated_server(new_plan)
                needs_dedicated_migration = bool(dedicated_server) and (not production or production.server_id != dedicated_server.id)

            try:
                provider = get_provider(card_provider_slug(subscription))
                subscription.billing_period = billing_period
                provider.change_subscription_plan(subscription, new_plan, charge_now=new_plan.requires_dedicated_server and not dedicated_server)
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

            if needs_dedicated_migration:
                # Real infrastructure move (backup -> teardown -> redeploy
                # on the dedicated server -> restore -> health check), not
                # just a resource-limit redeploy -- see
                # environments/dedicated_migration_tasks.py. Every
                # environment moves, not just production, since a
                # dedicated server is pinned to the whole workspace.
                from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server

                for env in subscription.project.environments.exclude(status="deleting"):
                    migrate_environment_to_dedicated_server.delay(env.id, dedicated_server.id)
            else:
                # Without this, the new plan's real CPU/RAM never actually
                # reaches the running container until whatever unrelated
                # deploy the customer happens to trigger next -- see
                # billing/tasks.py's redeploy_project_environments().
                from billing.tasks import redeploy_project_environments

                redeploy_project_environments(subscription)
            return Response({"changed": True, "checkout_required": False, "plan_id": str(new_plan.id), "plan_name": new_plan.name})

        if new_plan.requires_dedicated_server and not dedicated.server_for(subscription.project.workspace, subscription.project) \
                and not dedicated.sellable_region(new_plan, _project_region(subscription.project)):
            return _no_dedicated_server(new_plan)
        subscription.pending_plan = new_plan
        subscription.pending_billing_period = billing_period
        subscription.save(update_fields=["pending_plan", "pending_billing_period"])
        try:
            provider = get_provider(card_provider_slug(subscription))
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


class SubscriptionAddOnView(APIView):
    """
    PATCH /billing/subscriptions/{id}/add-ons/ -- self-service extra RAM/
    storage *under the customer's current plan*, distinct from
    SubscriptionChangePlanView's full plan swap above. Before this
    existed, extra_ram_gb/extra_storage_gb were real, billable fields
    (billing/tasks.py's nightly overage billing already charges for
    whatever's in them) that nothing customer-facing could ever actually
    set -- the only way to give a customer extra RAM was an operator
    hand-editing the Subscription row in Django Admin, and even then the
    running container never actually received it until this session's
    deployment_engine/coolify_engine.py._memory_limit() fix.

    Real rules, in order:
    1. Requires a live-billed subscription -- granting real extra
       resources against a subscription that's never actually been paid
       for isn't a state worth allowing.
    2. Each plan caps how much of each add-on it even offers
       (Plan.max_extra_ram_gb/max_extra_storage_gb -- 0 means "not offered
       on this plan, upgrade instead"). Never trust a value the frontend
       only limited client-side.
    3. An INCREASE in extra RAM must fit in the real free capacity of the
       server production is already running on -- this doesn't move the
       environment to a new server, so it's bounded by what that one
       machine actually has spare, not the shared pool at large. Blocked
       *before* any charge -- the customer must never pay for something
       that can't actually be delivered.
    4. Any increase (RAM or storage) is charged for real, right now
       (StripeProvider.charge_addon_now) -- not merely queued for the
       subscription's next invoice, which a buy-then-immediately-downgrade
       could dodge paying for entirely. The resource change is only
       applied after that charge succeeds. A decrease is free and
       immediate -- no refund logic, matching plain-language "you can
       always scale back down" expectations without over-engineering a
       proration refund nobody asked for.
    5. Stamps extra_usage_billed_through to the current period on any
       paid increase, so billing/tasks.py's nightly overage job (which
       keeps charging every *subsequent* period this add-on stays active)
       doesn't also charge again for the period this immediate charge
       already covered.
    """

    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, subscription_id):
        subscription = generics.get_object_or_404(
            Subscription.objects.for_user(request.user).select_related("plan", "project__workspace"),
            id=subscription_id,
        )
        if _billing_role(request.user, subscription.project) not in ADMIN_ROLES:
            return Response(
                {"error": {"code": "forbidden", "message": "Only owners/admins can change add-ons."}}, status=403
            )
        if not subscription.provider_subscription_id or subscription.status not in ["active", "past_due", "grace", "suspended"]:
            return Response(
                {"error": {"code": "not_live_billed", "message": "Complete checkout for your current plan before adding extra RAM or storage."}},
                status=409,
            )

        serializer = AddOnUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_ram = serializer.validated_data["extra_ram_gb"]
        new_storage = serializer.validated_data["extra_storage_gb"]
        plan = subscription.plan

        if new_ram > plan.max_extra_ram_gb:
            return Response(
                {"error": {"code": "exceeds_plan_ceiling", "message": (
                    f"'{plan.name}' offers at most {plan.max_extra_ram_gb}GB of extra RAM. Upgrade your plan for more."
                    if plan.max_extra_ram_gb else f"'{plan.name}' doesn't offer extra RAM. Upgrade your plan to get more RAM."
                )}},
                status=400,
            )
        if new_storage > plan.max_extra_storage_gb:
            return Response(
                {"error": {"code": "exceeds_plan_ceiling", "message": (
                    f"'{plan.name}' offers at most {plan.max_extra_storage_gb}GB of extra storage. Upgrade your plan for more."
                    if plan.max_extra_storage_gb else f"'{plan.name}' doesn't offer extra storage. Upgrade your plan to get more storage."
                )}},
                status=400,
            )

        old_ram, old_storage = subscription.extra_ram_gb, subscription.extra_storage_gb
        ram_increase = max(0, new_ram - old_ram)
        storage_increase = max(0, new_storage - old_storage)
        storage_decrease = max(0, old_storage - new_storage)

        production = _production_environment(subscription.project)

        if ram_increase:
            if not production or not production.server:
                return Response(
                    {"error": {"code": "no_server", "message": "This project has no production server to add RAM to yet."}}, status=409
                )
            # free_ram_mb() already excludes this project's own current
            # allocation is still counted against it (it's real RAM this
            # server has already committed) -- only the *increase* needs
            # to fit in whatever's left over.
            if production.server.free_ram_mb() < ram_increase * 1024:
                return Response(
                    {
                        "error": {
                            "code": "insufficient_capacity",
                            "message": f"The server this project runs on doesn't have {ram_increase}GB of free RAM available right now. An operator needs to add capacity first.",
                        }
                    },
                    status=409,
                )

        if storage_increase:
            if not production or not production.server:
                return Response(
                    {"error": {"code": "no_server", "message": "This project has no production server to add storage to yet."}}, status=409
                )
            if production.server.available_disk_gb(min_free_disk_percent()) < storage_increase:
                return Response(
                    {
                        "error": {
                            "code": "insufficient_capacity",
                            "message": f"The server this project runs on doesn't have {storage_increase}GB of free disk available right now. An operator needs to add capacity first.",
                        }
                    },
                    status=409,
                )

        if storage_decrease and production:
            new_total_storage = plan.storage_gb + new_storage
            try:
                used_gb = _current_disk_usage_gb(production)
            except StorageUsageUnavailable:
                return Response(
                    {"error": {"code": "usage_unavailable", "message": "Could not verify current disk usage right now -- try again shortly."}},
                    status=503,
                )
            if used_gb > new_total_storage:
                return Response(
                    {
                        "error": {
                            "code": "downgrade_below_usage",
                            "message": (
                                f"This project is already using {used_gb:.1f}GB, which is more than the "
                                f"{new_total_storage}GB this change would leave it with. Free up space first, or reduce storage less."
                            ),
                        }
                    },
                    status=409,
                )

        from billing.pricing import rule_price as _rule_price
        from billing.tasks import bill_extras

        stack = plan.stack
        annual = subscription.billing_period == "annual"
        increase_cents = ram_increase * _rule_price("ram_gb", stack, annual) + storage_increase * _rule_price("storage_gb", stack, annual)
        if increase_cents > 0:
            try:
                provider = get_provider(card_provider_slug(subscription))
                provider.charge_addon_now(
                    subscription,
                    description=f"Extra RAM/storage: +{ram_increase}GB RAM, +{storage_increase}GB storage",
                    amount_cents=increase_cents,
                )
            except Exception as exc:
                return Response({"error": {"code": "payment_failed", "message": str(exc)}}, status=402)
            bill_extras(subscription)  # what they already had, if this period is not billed yet
            # Prevents the nightly job from also billing this same period
            # for the add-on this immediate charge already covered --
            # future periods still bill normally as long as it stays on.
            subscription.extra_usage_billed_through = subscription.current_period_end or timezone.now()

        subscription.extra_ram_gb = new_ram
        subscription.extra_storage_gb = new_storage
        subscription.save(update_fields=["extra_ram_gb", "extra_storage_gb", "extra_usage_billed_through"])
        record(
            "subscription.addons_changed", subscription, actor=request.user,
            from_extra_ram_gb=old_ram, to_extra_ram_gb=new_ram,
            from_extra_storage_gb=old_storage, to_extra_storage_gb=new_storage,
            charged_cents=increase_cents,
        )

        # Extra RAM changes what the container's real memory limit should
        # be right now, not on whatever deploy happens to come next --
        # same reasoning as the plan-change redeploy above. Extra storage
        # has no equivalent enforcement point in this engine today (no
        # code path currently caps or resizes a container's real disk),
        # so it's billed and capacity-checked correctly but not yet
        # infrastructure-enforced -- documented honestly rather than
        # pretending otherwise.
        if new_ram != old_ram:
            from billing.tasks import redeploy_project_environments

            redeploy_project_environments(subscription)

        return Response(
            {
                "extra_ram_gb": subscription.extra_ram_gb,
                "extra_storage_gb": subscription.extra_storage_gb,
                "extra_ram_gb_monthly_cents": subscription.extra_ram_gb * _rule_price("ram_gb", stack),
                "extra_storage_gb_monthly_cents": subscription.extra_storage_gb * _rule_price("storage_gb", stack),
                "charged_cents": increase_cents,
            }
        )


def _my_custom_invoices(user):
    from billing.models import CustomInvoice

    return CustomInvoice.objects.filter(workspace__owner=user).exclude(status="void").select_related("workspace__owner", "project")


class CustomInvoiceListView(APIView):
    """GET /billing/custom-invoices/ -- invoices staff wrote for the requester's workspace (only the workspace owner sees them)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response({"card_available": bool(settings.STRIPE_SECRET_KEY), "results": [{
            "id": str(i.id), "number": i.number, "title": i.title, "project_name": i.project.name if i.project_id else "",
            "amount_cents": i.amount_cents, "currency": i.currency, "status": i.status, "due_date": i.due_date.isoformat() if i.due_date else None,
            "created_at": i.created_at.isoformat(), "note": i.note,
        } for i in _my_custom_invoices(request.user)]})


class CustomInvoicePdfView(APIView):
    """GET /billing/custom-invoices/<id>/pdf/ and .../receipt/ (paid only). Another customer's id is a 404."""

    permission_classes = [permissions.IsAuthenticated]
    receipt = False

    def get(self, request, invoice_id):
        from django.http import HttpResponse

        from billing import pdf

        inv = generics.get_object_or_404(_my_custom_invoices(request.user), id=invoice_id)
        if self.receipt and inv.status != "paid":
            return Response({"error": {"code": "not_paid", "message": "A receipt exists only for a paid invoice."}}, status=409)
        name = inv.number.replace("CINV-", "RCT-", 1) if self.receipt else inv.number
        response = HttpResponse(pdf.custom_invoice_pdf(inv, receipt=self.receipt), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{name}.pdf"'
        return response


class CustomReceiptPdfView(CustomInvoicePdfView):
    receipt = True


class CustomInvoicePayView(APIView):
    """POST /billing/custom-invoices/<id>/pay/ -- the address of a page to pay it once by card. It counts as paid when the provider's message arrives, never before."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, invoice_id):
        inv = generics.get_object_or_404(_my_custom_invoices(request.user), id=invoice_id)
        if inv.status != "pending":
            return Response({"error": {"code": "not_payable", "message": "This invoice is not waiting for payment."}}, status=409)
        if not settings.STRIPE_SECRET_KEY:
            return Response({"error": {"code": "card_unavailable", "message": "Card payments are not available here. Pay by bank transfer instead."}}, status=503)
        try:
            back = f"{settings.FRONTEND_URL}/invoices"
            session = get_provider("stripe").create_invoice_checkout(inv, f"{back}?checkout=success", f"{back}?checkout=cancelled")
        except Exception:
            logger.exception("Could not start the card payment of invoice %s", inv.number)
            return Response({"error": {"code": "checkout_failed", "message": "The card payment could not be started. Try again, or pay by bank transfer."}}, status=502)
        return Response({"checkout_url": session.checkout_url})

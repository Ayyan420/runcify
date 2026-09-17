from decimal import Decimal

from django.db import models

from core.models import SoftDeleteModel, SoftDeleteQuerySet, TimestampedModel, WorkspaceScopedQuerySet

STACK_CHOICES = [
    ("any", "Any stack"),
    ("odoo", "Odoo"),
    ("node", "Node.js"),
    ("python_django", "Django"),
    ("python_fastapi", "FastAPI"),
    ("python_flask", "Flask"),
    ("dockerfile", "Dockerfile"),
]


class PricingRule(TimestampedModel):
    """
    docs/dev/13-infrastructure-and-placement.md: the source of truth for
    what each unit of resource costs. A Plan's price is *computed* from
    these, not hand-typed -- see Plan.recalculate_price(). Change a rule
    here and re-run the "Recalculate price" admin action on affected Plans
    to push it through; existing Subscriptions keep whatever price was
    locked in at signup (see docs/dev/07-billing-state-machine.md) unless
    you explicitly reprice them.
    """

    RESOURCE_TYPE_CHOICES = [
        ("cpu_core", "CPU core (vCPU)"),
        ("ram_gb", "RAM (GB)"),
        ("storage_gb", "Storage (GB)"),
        ("worker", "Worker process"),
        ("staging_environment", "Extra staging environment"),
    ]

    resource_type = models.CharField(max_length=30, choices=RESOURCE_TYPE_CHOICES)
    stack = models.CharField(
        max_length=20,
        choices=[c for c in STACK_CHOICES if c[0] != "any"],
        blank=True,
        help_text="Blank = applies to any stack. A stack-specific rule overrides the blank/any rule.",
    )
    unit_price_monthly_cents = models.PositiveIntegerField()
    unit_price_annual_cents = models.PositiveIntegerField()
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [("resource_type", "stack")]
        ordering = ["resource_type", "stack"]

    def __str__(self):
        scope = self.stack or "any stack"
        return f"{self.get_resource_type_display()} ({scope}): {self.unit_price_monthly_cents}c/mo"


class Plan(TimestampedModel):
    """docs/dev/03-data-model.md: static catalog row, edited via the Ops Panel."""

    STACK_CHOICES = [
        ("any", "Any stack"),
        ("odoo", "Odoo"),
        ("node", "Node.js"),
        ("python_django", "Django"),
        ("python_fastapi", "FastAPI"),
        ("python_flask", "Flask"),
        ("dockerfile", "Dockerfile"),
    ]

    name = models.CharField(max_length=100)
    stack = models.CharField(max_length=20, choices=STACK_CHOICES, default="any")

    production_cpu = models.DecimalField(max_digits=4, decimal_places=1)
    production_ram_mb = models.PositiveIntegerField()
    production_workers = models.PositiveSmallIntegerField(
        default=0, help_text="Odoo-specific; 0 for stacks that don't use worker processes."
    )
    staging_cpu = models.DecimalField(max_digits=4, decimal_places=1)
    staging_ram_mb = models.PositiveIntegerField()
    storage_gb = models.PositiveIntegerField()
    included_staging_count = models.PositiveSmallIntegerField(default=1)
    backup_retention_daily = models.PositiveSmallIntegerField(default=7)
    backup_retention_weekly = models.PositiveSmallIntegerField(default=4)
    # docs/dev/16-backup-schedules.md: how many *scheduled* backups per day
    # for production environments on this plan. 0 = manual-only (no
    # automatic schedule). This is a frequency, separate from retention
    # (how long backups are kept) above.
    scheduled_backups_per_day = models.PositiveSmallIntegerField(default=1)

    # docs/dev/13-infrastructure-and-placement.md: Enterprise-tier plans
    # get a whole Server to themselves rather than sharing a pooled one.
    requires_dedicated_server = models.BooleanField(default=False)

    # billing/views.py's SubscriptionAddOnView: the ceiling a customer can
    # dial extra RAM/storage up to *on this plan*, on top of
    # production_ram_mb/storage_gb above -- not a separate plan tier. 0
    # means this plan doesn't offer that add-on at all (the customer must
    # upgrade to a plan that does, or one with more of it baked in as its
    # own base spec, to get more).
    max_extra_ram_gb = models.PositiveSmallIntegerField(
        default=0, help_text="Most extra RAM (GB) a customer can add on this plan. 0 = this add-on isn't offered on this plan."
    )
    max_extra_storage_gb = models.PositiveSmallIntegerField(
        default=0, help_text="Most extra storage (GB) a customer can add on this plan. 0 = this add-on isn't offered on this plan."
    )
    # environments/views.py's ProjectStagingEnvironmentCreateView: same
    # per-plan ceiling concept as the two above, on top of
    # included_staging_count. Previously there was no such field -- every
    # plan shared one hardcoded "3 extra" cap regardless of tier. Defaults
    # to 3 (not 0, unlike the RAM/storage add-ons above) specifically to
    # match that previous universal behavior exactly on existing plans;
    # lower it per plan to actually restrict it.
    max_extra_staging_count = models.PositiveSmallIntegerField(
        default=3, help_text="Most extra staging environments (beyond included_staging_count) a customer can add on this plan. 0 = this add-on isn't offered on this plan."
    )

    price_monthly_cents = models.PositiveIntegerField(
        help_text="Computed by the 'Recalculate price' admin action -- don't hand-edit except for a deliberate one-off override."
    )
    price_annual_cents = models.PositiveIntegerField(
        help_text="Computed by the 'Recalculate price' admin action -- don't hand-edit except for a deliberate one-off override."
    )
    stripe_price_monthly_id = models.CharField(max_length=255, blank=True)
    stripe_price_annual_id = models.CharField(max_length=255, blank=True)

    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["stack", "price_monthly_cents"]

    def __str__(self):
        return f"{self.name} ({self.get_stack_display()})"

    def meets_minimum_for(self, stack: str) -> bool:
        """
        Server-side plan validation -- docs/dev/04-api-reference.md:
        "the chosen plan must satisfy the stack's minimum resource
        requirements ... reject with a 400 if not, never rely on the
        frontend." Minimums per docs/README.md's illustrative benchmarks.
        """
        if stack == "odoo":
            return self.production_cpu >= 2 and self.production_ram_mb >= 4096
        return True

    def _rule(self, resource_type: str):
        return (
            PricingRule.objects.filter(resource_type=resource_type, stack=self.stack, is_active=True).first()
            or PricingRule.objects.filter(resource_type=resource_type, stack="", is_active=True).first()
        )

    def recalculate_price(self, save: bool = True):
        """
        docs/dev/13-infrastructure-and-placement.md: price = production
        resources + staging resources + storage, each priced by the
        matching PricingRule (stack-specific rule wins over the any-stack
        rule; missing rule = that component contributes 0, so an
        incomplete pricing catalog fails safe rather than raising).
        """
        ram_gb = Decimal(self.production_ram_mb) / 1024
        staging_ram_gb = Decimal(self.staging_ram_mb) / 1024

        components = [
            ("cpu_core", self.production_cpu),
            ("ram_gb", ram_gb),
            ("cpu_core", self.staging_cpu),
            ("ram_gb", staging_ram_gb),
            ("storage_gb", Decimal(self.storage_gb)),
            ("worker", Decimal(self.production_workers)),
        ]

        monthly = Decimal(0)
        annual = Decimal(0)
        for resource_type, quantity in components:
            rule = self._rule(resource_type)
            if not rule or quantity <= 0:
                continue
            monthly += quantity * rule.unit_price_monthly_cents
            annual += quantity * rule.unit_price_annual_cents

        self.price_monthly_cents = int(monthly)
        self.price_annual_cents = int(annual)
        if save:
            self.save(update_fields=["price_monthly_cents", "price_annual_cents"])
        return self.price_monthly_cents, self.price_annual_cents


class SubscriptionQuerySet(SoftDeleteQuerySet, WorkspaceScopedQuerySet):
    workspace_lookup = "project__workspace"


class Subscription(SoftDeleteModel):
    """
    docs/dev/07-billing-state-machine.md: one Subscription per Project for
    MVP. `status` transitions are driven only by verified payment webhooks
    or the nightly reconciliation job -- never by a view directly.
    """

    STATUS_CHOICES = [
        ("trialing", "Trialing"),
        ("active", "Active"),
        ("past_due", "Past due"),
        ("grace", "Grace period"),
        ("suspended", "Suspended"),
        ("expired", "Expired"),
        ("cancelled", "Cancelled"),
    ]
    BILLING_PERIOD_CHOICES = [("monthly", "Monthly"), ("annual", "Annual")]

    project = models.OneToOneField(
        "projects.Project", on_delete=models.CASCADE, related_name="subscription"
    )
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="trialing")
    billing_period = models.CharField(max_length=10, choices=BILLING_PERIOD_CHOICES)

    trial_ends_at = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    # billing/tasks.py's _escalate_past_due(): the anchor the real
    # past_due -> grace -> suspended escalation is measured from. Set the
    # moment a payment first fails (billing/webhooks.py's
    # _on_payment_failed), cleared the moment a payment succeeds again
    # (_on_invoice_paid). Before this field existed, nothing ever measured
    # how long a subscription had been past_due, so nothing ever moved it
    # further -- a failed card just sat at "past_due" forever with full
    # access still granted.
    past_due_at = models.DateTimeField(null=True, blank=True)

    # docs/dev/14-payment-providers.md: which processor handles this
    # subscription -- "stripe" for MVP, extensible per-subscription so a
    # later-added provider doesn't require migrating existing customers.
    payment_provider = models.CharField(max_length=30, default="stripe")
    provider_customer_id = models.CharField(max_length=255, blank=True)
    provider_subscription_id = models.CharField(max_length=255, blank=True)

    # docs/dev/07-billing-state-machine.md: a plan change on a subscription
    # that isn't actively billed yet (trialing, or otherwise has no live
    # provider_subscription_id) must go through checkout before it takes
    # effect -- billing/views.py's SubscriptionChangePlanView stages the
    # requested plan here and billing/webhooks.py's checkout_completed
    # handler is what actually applies it. A subscription with a live
    # Stripe subscription instead swaps immediately with proration, since
    # that customer is already paying.
    pending_plan = models.ForeignKey(
        Plan, on_delete=models.SET_NULL, null=True, blank=True, related_name="pending_subscriptions"
    )
    pending_billing_period = models.CharField(max_length=10, choices=BILLING_PERIOD_CHOICES, blank=True)

    extra_staging_count = models.PositiveSmallIntegerField(default=0)
    extra_storage_gb = models.PositiveIntegerField(default=0)
    extra_ram_gb = models.PositiveIntegerField(default=0)
    # docs/dev/07-billing-state-machine.md: billing/tasks.py's nightly
    # overage billing charges extra_staging_count/extra_storage_gb/
    # extra_ram_gb once per billing period -- this stamp is what makes
    # that idempotent (only bill again once current_period_end has moved
    # past it).
    extra_usage_billed_through = models.DateTimeField(null=True, blank=True)

    objects = SubscriptionQuerySet.as_manager()

    def __str__(self):
        return f"{self.project} — {self.status}"


class InvoiceQuerySet(WorkspaceScopedQuerySet):
    workspace_lookup = "subscription__project__workspace"


class Invoice(TimestampedModel):
    """
    docs/dev/14-payment-providers.md: the customer-visible billing/payment
    history. Populated from provider webhooks (see
    billing/webhooks.py:_on_invoice_paid/_on_payment_failed) -- never
    created directly by a customer-facing view.
    """

    STATUS_CHOICES = [("paid", "Paid"), ("failed", "Failed")]

    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="invoices")
    amount_cents = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    provider_invoice_id = models.CharField(max_length=255, blank=True)

    objects = InvoiceQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.subscription.project} — {self.amount_cents}c ({self.status})"


class ProcessedWebhookEvent(models.Model):
    """
    docs/dev/07-billing-state-machine.md: idempotency guard for payment
    provider webhook retries -- if the event key ("<provider>:<event id>")
    has been seen, acknowledge and do nothing else. Provider-prefixed so
    two providers' event IDs can never collide.
    """

    event_key = models.CharField(max_length=255, primary_key=True)
    processed_at = models.DateTimeField(auto_now_add=True)

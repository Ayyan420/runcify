from django.contrib import admin

from billing.models import PlanRegionPrice, PlanServerSize, CustomInvoice, CustomInvoiceLine, Invoice, Plan, PricingRule, Subscription


@admin.register(PricingRule)
class PricingRuleAdmin(admin.ModelAdmin):
    list_display = ["resource_type", "stack", "unit_price_monthly_cents", "unit_price_annual_cents", "is_active"]
    list_filter = ["resource_type", "stack", "is_active"]
    search_fields = ["resource_type", "stack"]


@admin.action(description="Recalculate price from current pricing rules")
def recalculate_prices(modeladmin, request, queryset):
    for plan in queryset:
        plan.recalculate_price()


class PlanRegionPriceInline(admin.TabularInline):
    model = PlanRegionPrice
    extra = 0
    verbose_name_plural = "Prices per region (the whole price there; no row = plan price plus the region's surcharge)"


class PlanServerSizeInline(admin.TabularInline):
    model = PlanServerSize
    extra = 0
    verbose_name_plural = "Server size per cloud (only for a plan with its own server that is bought automatically)"


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = [
        "name", "stack", "production_cpu", "production_ram_mb", "production_workers",
        "requires_dedicated_server", "scheduled_backups_per_day", "price_monthly_cents", "is_active",
    ]
    list_filter = ["stack", "is_active", "requires_dedicated_server"]
    fieldsets = [
        (None, {"fields": ["name", "stack", "is_active", "requires_dedicated_server"]}),
        ("Production resources", {"fields": ["production_cpu", "production_ram_mb", "production_workers"]}),
        ("Staging resources", {
            "description": "Type exact amounts, or fill a percent of production (the percent wins, rounded down to 64 MB / 0.05 core). Platform minimums apply (Platform configuration, Sizing rules).",
            "fields": ["staging_cpu", "staging_ram_mb", "staging_cpu_percent", "staging_ram_percent", "included_staging_count", "sizing_preview"],
        }),
        ("Rules for this plan", {"fields": ["staff_only", "allow_trial", "dev_instances_allowed", "staging_sleep_hours", "regions"]}),
        ("Pricing table", {"fields": ["is_featured", "features_text"]}),
        ("Storage and backups", {"fields": ["storage_gb", "backup_retention_daily", "backup_retention_weekly", "scheduled_backups_per_day"]}),
        (
            "Extra RAM / storage / staging add-ons",
            {
                "description": "How far a customer can dial extra RAM/storage/staging up on this plan. 0 means this plan doesn't offer that add-on at all -- the customer has to upgrade plans instead.",
                "fields": ["max_extra_ram_gb", "max_extra_storage_gb", "max_extra_staging_count"],
            },
        ),
        ("Computed price", {"fields": ["price_monthly_cents", "price_annual_cents"]}),
        ("Stripe mapping", {"fields": ["stripe_price_monthly_id", "stripe_price_annual_id"]}),
    ]
    actions = [recalculate_prices]
    inlines = [PlanRegionPriceInline, PlanServerSizeInline]
    readonly_fields = ["sizing_preview"]
    filter_horizontal = ["regions"]
    search_fields = ["name", "stack"]

    @admin.display(description="What this adds up to")
    def sizing_preview(self, obj):
        from billing import sizing

        if not obj or not obj.pk:
            return "Save the plan to see the result."
        problems = sizing.problems(obj)
        return sizing.preview(obj) + ("  PROBLEMS: " + " ".join(problems) if problems else "  Looks fine.")


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ["subscription", "amount_cents", "status", "provider_invoice_id", "created_at"]
    list_filter = ["status"]
    search_fields = ["subscription__project__name", "provider_invoice_id"]
    readonly_fields = [f.name for f in Invoice._meta.fields]  # populated only by webhooks, see billing/webhooks.py

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False  # invoices are the billing record


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = [
        "project", "plan", "status", "billing_period", "payment_provider",
        "pending_plan", "extra_staging_count", "extra_storage_gb", "extra_ram_gb",
        "trial_ends_at", "current_period_end",
    ]
    list_filter = ["status", "billing_period", "payment_provider"]
    search_fields = ["project__name", "provider_customer_id", "provider_subscription_id"]
    # docs/dev/08-security-model.md: staff actions on customer data still
    # need an audit trail -- consider wiring save_model()/delete_model()
    # to audit.models.record() before this handles real customer changes.


from django.contrib import messages  # noqa: E402
from django.urls import path, reverse  # noqa: E402
from django.utils.html import format_html  # noqa: E402

from billing import manual  # noqa: E402
from billing.models import ManualPayment, ManualPaymentMethod  # noqa: E402


@admin.register(ManualPaymentMethod)
class ManualPaymentMethodAdmin(admin.ModelAdmin):
    list_display = ["title", "is_active"]


@admin.register(ManualPayment)
class ManualPaymentAdmin(admin.ModelAdmin):
    list_display = ["subscription", "months", "amount", "reference", "status", "created_at"]
    list_filter = ["status"]
    search_fields = ["reference", "subscription__project__name", "submitted_by__email"]
    readonly_fields = ["subscription", "method", "submitted_by", "months", "amount_cents", "reference", "receipt_link", "reviewed_by", "reviewed_at", "created_at"]
    fields = readonly_fields + ["status", "reviewer_note"]
    actions = ["approve_selected", "reject_selected"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False  # a payment record is part of the money trail; reject it instead

    @admin.display(description="Amount")
    def amount(self, obj):
        return f"${obj.amount_cents / 100:,.2f}"

    @admin.display(description="Receipt")
    def receipt_link(self, obj):
        return format_html('<a href="{}" target="_blank">Open receipt</a>', reverse("admin:billing_manualpayment_receipt", args=[obj.pk]))

    def get_urls(self):
        return [path("<uuid:pk>/receipt/", self.admin_site.admin_view(self.receipt_view), name="billing_manualpayment_receipt")] + super().get_urls()

    def receipt_view(self, request, pk):
        from django.shortcuts import get_object_or_404

        from core.files import private_file_response

        payment = get_object_or_404(ManualPayment, pk=pk)
        return private_file_response(payment.receipt, "receipt")

    @admin.action(description="Approve selected payments")
    def approve_selected(self, request, queryset):
        for payment in queryset:
            try:
                manual.approve(payment, request.user)
                self.message_user(request, f"Approved {payment.subscription.project.name}: {payment.months} month(s), ${payment.amount_cents / 100:,.2f}. The customer was notified.", messages.SUCCESS)
            except manual.ManualPaymentError as exc:
                self.message_user(request, f"{payment}: {exc}", messages.WARNING)

    @admin.action(description="Reject selected payments (uses the reviewer note)")
    def reject_selected(self, request, queryset):
        for payment in queryset:
            try:
                manual.reject(payment, request.user, payment.reviewer_note or "The transfer could not be matched to your receipt.")
                self.message_user(request, f"Rejected the payment for {payment.subscription.project.name}. The customer was told why.", messages.SUCCESS)
            except manual.ManualPaymentError as exc:
                self.message_user(request, f"{payment}: {exc}", messages.WARNING)


class CustomInvoiceLineInline(admin.TabularInline):
    model = CustomInvoiceLine
    extra = 1


@admin.register(CustomInvoice)
class CustomInvoiceAdmin(admin.ModelAdmin):
    """Write an invoice for a customer: pick their workspace, add lines, save. The number and total are worked out for you and the
    customer is emailed (untick 'Send to customer' to keep it quiet). When the money arrives, use 'Mark paid'."""

    list_display = ["number", "title", "workspace", "amount_display", "status", "due_date", "sent_at"]
    list_filter = ["status"]
    search_fields = ["number", "title", "workspace__name", "workspace__owner__email"]
    autocomplete_fields = ["workspace", "project"]
    inlines = [CustomInvoiceLineInline]
    readonly_fields = ["number", "amount_display", "paid_at", "sent_at"]
    fields = ["workspace", "project", "title", "note", "due_date", "send_to_customer", "status", "number", "amount_display", "sent_at", "paid_at"]
    actions = ["mark_paid", "void_selected", "resend"]

    @admin.display(description="Amount")
    def amount_display(self, obj):
        from billing.custom_invoices import money
        return money(obj.amount_cents, obj.currency) if obj.pk else "-"

    def has_delete_permission(self, request, obj=None):
        return False  # a money record: void it instead

    def get_readonly_fields(self, request, obj=None):
        base = list(self.readonly_fields)
        return base + ["workspace", "project", "title"] if obj and obj.number else base

    def save_related(self, request, form, formsets, change):
        from django.contrib import messages

        from billing import custom_invoices

        super().save_related(request, form, formsets, change)
        try:
            custom_invoices.issue_if_new(form.instance, request.user)
        except ValueError as exc:
            messages.error(request, str(exc))

    @admin.action(description="Mark paid (money received)")
    def mark_paid(self, request, queryset):
        from billing import custom_invoices

        n = sum(custom_invoices.mark_paid(i, request.user) for i in queryset)
        self.message_user(request, f"{n} invoice(s) marked paid and the customers told.")

    @admin.action(description="Cancel (void) unpaid invoices")
    def void_selected(self, request, queryset):
        from billing import custom_invoices

        n = sum(custom_invoices.void(i) for i in queryset)
        self.message_user(request, f"{n} invoice(s) cancelled.")

    @admin.action(description="Send the invoice to the customer again")
    def resend(self, request, queryset):
        from billing import custom_invoices

        for i in queryset.filter(status="pending"):
            custom_invoices.send(i, "issued")
        self.message_user(request, "Sent.")

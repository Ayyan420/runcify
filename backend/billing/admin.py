from django.contrib import admin

from billing.models import Invoice, Plan, PricingRule, Subscription


@admin.register(PricingRule)
class PricingRuleAdmin(admin.ModelAdmin):
    list_display = ["resource_type", "stack", "unit_price_monthly_cents", "unit_price_annual_cents", "is_active"]
    list_filter = ["resource_type", "stack", "is_active"]


@admin.action(description="Recalculate price from current pricing rules")
def recalculate_prices(modeladmin, request, queryset):
    for plan in queryset:
        plan.recalculate_price()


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
        ("Staging resources", {"fields": ["staging_cpu", "staging_ram_mb", "included_staging_count"]}),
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


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ["subscription", "amount_cents", "status", "provider_invoice_id", "created_at"]
    list_filter = ["status"]
    search_fields = ["subscription__project__name", "provider_invoice_id"]
    readonly_fields = [f.name for f in Invoice._meta.fields]  # populated only by webhooks, see billing/webhooks.py

    def has_add_permission(self, request):
        return False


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

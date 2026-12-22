from rest_framework import serializers

from billing.models import Invoice, Plan, PricingRule, Subscription
from branding.models import PlatformConfig


def _rule_price(resource_type: str, stack: str, annual: bool = False):
    rule = (
        PricingRule.objects.filter(resource_type=resource_type, stack=stack, is_active=True).first()
        or PricingRule.objects.filter(resource_type=resource_type, stack="", is_active=True).first()
    )
    if not rule:
        return 0
    return rule.unit_price_annual_cents if annual else rule.unit_price_monthly_cents


class PlanSerializer(serializers.ModelSerializer):
    currency_code = serializers.SerializerMethodField()
    extra_staging_monthly_cents = serializers.SerializerMethodField()
    extra_staging_annual_cents = serializers.SerializerMethodField()
    extra_storage_gb_monthly_cents = serializers.SerializerMethodField()
    extra_ram_gb_monthly_cents = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = [
            "id", "name", "stack",
            "production_cpu", "production_ram_mb",
            "production_workers",
            "staging_cpu", "staging_ram_mb",
            "storage_gb", "included_staging_count",
            "backup_retention_daily", "backup_retention_weekly", "scheduled_backups_per_day",
            "requires_dedicated_server", "max_extra_ram_gb", "max_extra_storage_gb", "max_extra_staging_count",
            "price_monthly_cents", "price_annual_cents", "currency_code",
            "extra_staging_monthly_cents", "extra_staging_annual_cents",
            "extra_storage_gb_monthly_cents", "extra_ram_gb_monthly_cents",
            "stripe_price_monthly_id", "stripe_price_annual_id",
            "is_featured", "features_text", "allow_trial", "dev_instances_allowed", "region_codes",
        ]

    region_codes = serializers.SerializerMethodField()

    def get_region_codes(self, obj):
        return list(obj.regions.values_list("code", flat=True))

    def get_currency_code(self, obj):
        platform = PlatformConfig.objects.first()
        return getattr(platform, "currency_code", "USD")

    def get_extra_staging_monthly_cents(self, obj):
        return _rule_price("staging_environment", obj.stack)

    def get_extra_staging_annual_cents(self, obj):
        return _rule_price("staging_environment", obj.stack, annual=True)

    def get_extra_storage_gb_monthly_cents(self, obj):
        return _rule_price("storage_gb", obj.stack)

    def get_extra_ram_gb_monthly_cents(self, obj):
        return _rule_price("ram_gb", obj.stack)


class SubscriptionSerializer(serializers.ModelSerializer):
    plan = PlanSerializer(read_only=True)

    class Meta:
        model = Subscription
        fields = [
            "id", "plan", "status", "billing_period", "trial_ends_at", "current_period_end",
            "extra_staging_count", "extra_storage_gb", "extra_ram_gb",
        ]
        read_only_fields = fields


class ChangePlanSerializer(serializers.Serializer):
    plan_id = serializers.UUIDField()
    billing_period = serializers.ChoiceField(choices=["monthly", "annual"], required=False)


class AddOnUpdateSerializer(serializers.Serializer):
    """
    billing/views.py's SubscriptionAddOnView: self-service extra RAM/
    storage under the *current* plan, distinct from a full plan change.
    Absolute values (not deltas) -- the same way the plan picker sends a
    whole new plan_id rather than "add one tier," so a slow double-click
    can't double-apply.
    """

    extra_ram_gb = serializers.IntegerField(min_value=0, max_value=64)
    extra_storage_gb = serializers.IntegerField(min_value=0, max_value=1000)


class InvoiceSerializer(serializers.ModelSerializer):
    project_name = serializers.CharField(source="subscription.project.name", read_only=True)
    number = serializers.SerializerMethodField()

    def get_number(self, obj):
        from billing.pdf import invoice_number

        return invoice_number(obj)

    class Meta:
        model = Invoice
        fields = ["id", "number", "project_name", "amount_cents", "status", "created_at"]
        read_only_fields = fields

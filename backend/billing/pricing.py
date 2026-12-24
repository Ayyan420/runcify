"""What a project costs beyond its plan price: extra environments, storage and RAM, and the region. The same sum for every way of paying."""
from billing.models import PricingRule


def rule_price(resource_type: str, stack: str, annual: bool = False) -> int:
    rule = (
        PricingRule.objects.filter(resource_type=resource_type, stack=stack, is_active=True).first()
        or PricingRule.objects.filter(resource_type=resource_type, stack="", is_active=True).first()
    )
    if not rule:
        return 0
    return rule.unit_price_annual_cents if annual else rule.unit_price_monthly_cents


def region_of(project) -> str:
    production = project.environments.filter(kind="production").select_related("server").first()
    return production.server.region if production and production.server else project.region_code


def region_cents(plan, region_code: str, annual: bool = False) -> int:
    """The difference a region makes: the plan's own price there, else the region's surcharge. A free plan stays free."""
    from infrastructure.models import DeploymentRegion

    base = plan.price_annual_cents if annual else plan.price_monthly_cents
    if not region_code or not base:
        return 0
    own = plan.region_prices.filter(region__code=region_code).first()
    if own:
        return (own.price_annual_cents if annual else own.price_monthly_cents) - base
    region = DeploymentRegion.objects.filter(code=region_code).first()
    return region.monthly_adjustment_cents * (12 if annual else 1) if region else 0


def extras_cents(sub, annual: bool | None = None) -> int:
    """Everything on top of the plan price for one period (by default the subscription's own period)."""
    if annual is None:
        annual = sub.billing_period == "annual"
    stack = sub.plan.stack
    return (
        sub.extra_staging_count * rule_price("staging_environment", stack, annual)
        + sub.extra_storage_gb * rule_price("storage_gb", stack, annual)
        + sub.extra_ram_gb * rule_price("ram_gb", stack, annual)
        + region_cents(sub.plan, region_of(sub.project), annual)
    )


def total_cents(sub, annual: bool | None = None) -> int:
    if annual is None:
        annual = sub.billing_period == "annual"
    return max(0, (sub.plan.price_annual_cents if annual else sub.plan.price_monthly_cents) + extras_cents(sub, annual))


def monthly_cents(sub) -> int:
    return round(total_cents(sub) / 12) if sub.billing_period == "annual" else total_cents(sub)

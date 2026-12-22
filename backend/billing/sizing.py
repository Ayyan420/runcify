"""Plan sizing rules: how big a staging environment is, and whether a plan's numbers make sense together.

A plan has its own production size and its own staging size. The staging size can be typed as an exact amount, or as a PERCENT of
production (percent wins when filled), rounded DOWN to a clean step (64 MB of RAM, 0.05 of a core) so plans give tidy numbers.
The platform minimums (Admin, Platform config, Sizing rules) are a floor for staging and production; a plan that breaks them is refused
when it is saved, with a plain sentence saying which number to change. Everything that needs a staging size reads it from here."""
import math
from decimal import Decimal

RAM_STEP, CPU_STEP = 64, Decimal("0.05")


def minimums() -> dict:
    from branding.models import PlatformConfig

    p = PlatformConfig.objects.first()
    return {
        "staging_ram_mb": getattr(p, "min_staging_ram_mb", 256), "staging_cpu": Decimal(str(getattr(p, "min_staging_cpu", "0.2"))),
        "production_ram_mb": getattr(p, "min_production_ram_mb", 512), "production_cpu": Decimal(str(getattr(p, "min_production_cpu", "0.5"))),
    }


def staging_from_percent(production_ram_mb: int, production_cpu, ram_percent, cpu_percent, floor=None):
    """(ram_mb, cpu) for ONE staging from the percents (None keeps that value for the caller). Never below the platform minimum."""
    floor = floor or minimums()
    ram = cpu = None
    if ram_percent:
        ram = max(math.floor(production_ram_mb * ram_percent / 100 / RAM_STEP + 1e-9) * RAM_STEP, floor["staging_ram_mb"])
    if cpu_percent:
        steps = (Decimal(str(production_cpu)) * Decimal(cpu_percent) / 100 / CPU_STEP).to_integral_value(rounding="ROUND_FLOOR")
        cpu = max(steps * CPU_STEP, floor["staging_cpu"])
    return ram, cpu


def problems(plan) -> list[str]:
    """Plain sentences for everything wrong with this plan's sizes (empty = fine)."""
    m, out = minimums(), []
    prod_ram, prod_cpu = plan.production_ram_mb, Decimal(str(plan.production_cpu))
    st_ram, st_cpu = plan.staging_ram_mb, Decimal(str(plan.staging_cpu))
    if prod_ram < m["production_ram_mb"]:
        out.append(f"Production RAM {prod_ram} MB is under the platform minimum of {m['production_ram_mb']} MB. Raise it, or lower the minimum in Platform config, Sizing rules.")
    if prod_cpu < m["production_cpu"]:
        out.append(f"Production CPU {prod_cpu} is under the platform minimum of {m['production_cpu']} cores.")
    if st_ram < m["staging_ram_mb"]:
        out.append(f"Staging RAM {st_ram} MB is under the platform minimum of {m['staging_ram_mb']} MB: a staging that small cannot start the app.")
    if st_cpu < m["staging_cpu"]:
        out.append(f"Staging CPU {st_cpu} is under the platform minimum of {m['staging_cpu']} cores.")
    if st_ram > prod_ram:
        out.append(f"A staging ({st_ram} MB) is bigger than production ({prod_ram} MB). Lower the staging RAM or its percent.")
    if st_cpu > prod_cpu:
        out.append(f"A staging ({st_cpu} cores) is bigger than production ({prod_cpu} cores).")
    return out


def preview(plan) -> str:
    """One line for the admin: what the plan gives, with every staging counted."""
    n = plan.included_staging_count
    st_ram = plan.staging_ram_mb
    return (f"Production {plan.production_ram_mb} MB / {plan.production_cpu} cores. Each staging {st_ram} MB / {plan.staging_cpu} cores "
            f"({round(st_ram / plan.production_ram_mb * 100) if plan.production_ram_mb else 0}% of production). "
            f"{n} included staging(s) use {n * st_ram} MB in all, on top of production.")

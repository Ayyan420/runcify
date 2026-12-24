import type { Plan } from "./types";

/** What a plan costs in a region: its own price there, else the plan price plus the region's surcharge. A free plan stays free. */
export function planCents(plan: Plan, annual: boolean, region = "", surcharge = 0): number {
  const own = plan.region_prices?.[region];
  if (own) return own[annual ? 1 : 0];
  const base = annual ? plan.price_annual_cents : plan.price_monthly_cents;
  return base ? Math.max(0, base + surcharge * (annual ? 12 : 1)) : 0;
}

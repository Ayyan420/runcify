"""
UNFOLD["DASHBOARD_CALLBACK"] target -- replaces the default Django Admin
home page (a flat A-Z app/model list) with real operational KPIs, so an
operator sees platform health at a glance instead of a directory listing.
Every figure here is a real query against the live tables, not a mock --
see templates/admin/index.html for how this context gets rendered.
"""

import json
from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone


def _money(cents: int, currency_code: str) -> str:
    return f"{(cents or 0) / 100:,.2f} {currency_code}"


def dashboard_callback(request, context):
    from accounts.models import User
    from billing.models import Invoice, Subscription
    from branding.models import PlatformConfig
    from environments.models import Deployment
    from infrastructure.models import Server
    from projects.models import Project

    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)
    currency_code = getattr(PlatformConfig.objects.first(), "currency_code", "USD")

    active_projects = Project.objects.alive().count()
    at_risk_subscriptions = Subscription.objects.filter(
        status__in=["past_due", "grace", "suspended"]
    ).count()
    new_users_this_week = User.objects.filter(created_at__gte=week_start).count()

    revenue_this_month_cents = (
        Invoice.objects.filter(status="paid", created_at__gte=month_start).aggregate(total=Sum("amount_cents"))[
            "total"
        ]
        or 0
    )

    servers = list(Server.objects.filter(status="active"))
    total_ram_mb = sum(s.total_ram_mb for s in servers) or 1
    allocated_ram_mb = sum(s.allocated_ram_mb() for s in servers)
    capacity_pct = round(min(allocated_ram_mb / total_ram_mb, 1) * 100)

    revenue_months = []
    revenue_totals = []
    for offset in range(5, -1, -1):
        # Walk back `offset` months from the current month start.
        year, month = now.year, now.month
        month -= offset
        while month <= 0:
            month += 12
            year -= 1
        period_start = now.replace(year=year, month=month, day=1, hour=0, minute=0, second=0, microsecond=0)
        next_month = month + 1
        next_year = year
        if next_month > 12:
            next_month = 1
            next_year += 1
        period_end = period_start.replace(year=next_year, month=next_month)
        total = (
            Invoice.objects.filter(status="paid", created_at__gte=period_start, created_at__lt=period_end).aggregate(
                total=Sum("amount_cents")
            )["total"]
            or 0
        )
        revenue_months.append(period_start.strftime("%b"))
        revenue_totals.append(round(total / 100, 2))

    recent_deployments = list(
        Deployment.objects.select_related("environment__project")
        .order_by("-created_at")[:6]
    )

    context.update(
        {
            "kpi_active_projects": active_projects,
            "kpi_revenue_this_month": _money(revenue_this_month_cents, currency_code),
            "kpi_capacity_pct": capacity_pct,
            "kpi_capacity_detail": f"{allocated_ram_mb / 1024:.1f} / {total_ram_mb / 1024:.1f} GB RAM allocated",
            "kpi_at_risk_subscriptions": at_risk_subscriptions,
            "kpi_new_users_this_week": new_users_this_week,
            "revenue_chart_data": json.dumps(
                {
                    "labels": revenue_months,
                    "datasets": [
                        {
                            "label": f"Revenue ({currency_code})",
                            "data": revenue_totals,
                            "backgroundColor": "var(--color-primary-500)",
                            "borderRadius": 6,
                        }
                    ],
                }
            ),
            "recent_deployments": recent_deployments,
        }
    )
    return context

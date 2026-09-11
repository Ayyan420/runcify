from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView
from rest_framework import generics, permissions
from unfold.views import UnfoldModelAdminViewMixin

from infrastructure.models import DeploymentRegion
from infrastructure.serializers import DeploymentRegionSerializer


class DeploymentRegionListView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = DeploymentRegionSerializer

    def get_queryset(self):
        return DeploymentRegion.objects.filter(is_active=True).select_related("provider_account")


class ServerMonitorView(UnfoldModelAdminViewMixin, TemplateView):
    """
    Admin-only per-Server monitoring page (ServerAdmin's "Monitor" row
    button). Real data only: capacity math comes straight from
    Server.allocated_ram_mb()/free_ram_mb() (docs/dev/13-infrastructure-
    and-placement.md's own placement math), and live CPU/RAM comes from
    the same real PrometheusClient the customer-facing Monitor tab uses
    (deployment_engine/prometheus.py) -- summed across every Environment
    actually scheduled on this box. If Prometheus isn't configured, or
    hasn't scraped these containers yet, this says so plainly rather than
    inventing a number.
    """

    title = "Server monitor"
    permission_required = ("infrastructure.view_server",)
    template_name = "admin/infrastructure/server/monitor.html"

    def get_context_data(self, **kwargs):
        from deployment_engine.prometheus import PrometheusClient, PrometheusUnavailable
        from environments.models import Deployment, Environment
        from infrastructure.models import Server

        context = super().get_context_data(**kwargs)
        server = get_object_or_404(Server, pk=kwargs["object_id"])

        environments = list(
            Environment.objects.filter(server=server)
            .exclude(status__in=["stopped", "deleting"])
            .select_related("project__subscription__plan")
            .order_by("project__name", "kind")
        )

        recent_deployments = list(
            Deployment.objects.filter(environment__server=server)
            .select_related("environment__project")
            .order_by("-created_at")[:8]
        )

        allocated_ram_mb = server.allocated_ram_mb()
        capacity_pct = round(min(allocated_ram_mb / server.total_ram_mb, 1) * 100) if server.total_ram_mb else 0

        live_cpu_percent = None
        live_ram_used_mb = None
        live_note = None
        client = PrometheusClient()
        if not client.base_url:
            live_note = "Prometheus is not configured (set PROMETHEUS_URL) -- showing allocation math only."
        else:
            total_cpu, total_ram, ok_count = 0.0, 0, 0
            for env in environments:
                try:
                    metrics = client.metrics(env)
                except PrometheusUnavailable:
                    continue
                total_cpu += metrics.cpu_percent
                total_ram += metrics.ram_used_mb
                ok_count += 1
            if ok_count:
                live_cpu_percent = round(total_cpu, 1)
                live_ram_used_mb = total_ram
            elif environments:
                live_note = "Prometheus is configured but returned no data yet for any environment on this server."

        context.update(
            {
                "server": server,
                "environments": environments,
                "allocated_ram_gb": round(allocated_ram_mb / 1024, 2),
                "free_ram_gb": round(server.free_ram_mb() / 1024, 2),
                "total_ram_gb": round(server.total_ram_mb / 1024, 2),
                "capacity_pct": capacity_pct,
                "live_cpu_percent": live_cpu_percent,
                "live_ram_used_gb": round(live_ram_used_mb / 1024, 2) if live_ram_used_mb is not None else None,
                "live_note": live_note,
                "recent_deployments": recent_deployments,
                "monthly_cost_dollars": f"{server.monthly_cost_cents / 100:,.2f}",
            }
        )
        return context

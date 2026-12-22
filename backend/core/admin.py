from django.contrib import admin
from django.utils import timezone

from core.heartbeat import quiet_limit
from core.models import JobHeartbeat


@admin.register(JobHeartbeat)
class JobHeartbeatAdmin(admin.ModelAdmin):
    """When each scheduled job last ran. 'Late' means the scheduler (celery beat) or the worker may have stopped."""

    list_display = ["name", "last_run", "state", "detail"]
    readonly_fields = ["name", "last_run", "ok", "detail"]
    fields = readonly_fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="State")
    def state(self, obj):
        if not obj.ok:
            return "Last run failed"
        return "Late" if timezone.now() - obj.last_run > quiet_limit(obj.name) else "On time"


class ReadOnlyAdmin(admin.ModelAdmin):
    """For records the platform writes itself: look, search and filter, never edit."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


def _register_monitoring():
    from accounts.models import KnownDevice
    from billing.models import ProcessedWebhookEvent
    from environments.models import MetricSample, RequestStat, RouteStat, UptimeCheck

    @admin.register(UptimeCheck)
    class UptimeCheckAdmin(ReadOnlyAdmin):
        """Each probe of a customer site: did it answer, how fast."""

        list_display = ["environment", "ok", "status_code", "response_ms", "created_at"]
        list_filter = ["ok", "created_at"]
        search_fields = ["environment__project__name", "environment__branch"]
        date_hierarchy = "created_at"

    @admin.register(MetricSample)
    class MetricSampleAdmin(ReadOnlyAdmin):
        """Recorded CPU, memory and network of running apps."""

        list_filter = ["created_at"]
        search_fields = ["environment__project__name"]
        date_hierarchy = "created_at"

    @admin.register(RequestStat)
    class RequestStatAdmin(ReadOnlyAdmin):
        """Traffic counted from the proxy's access log."""

        list_filter = ["created_at"]
        search_fields = ["environment__project__name"]
        date_hierarchy = "created_at"

    @admin.register(RouteStat)
    class RouteStatAdmin(ReadOnlyAdmin):
        """The slowest and busiest routes of customer apps."""

        search_fields = ["environment__project__name", "route"]

    @admin.register(KnownDevice)
    class KnownDeviceAdmin(ReadOnlyAdmin):
        """Browsers people have signed in from (a name only, never an address). Useful when a customer asks about a sign-in alert."""

        list_display = ["user", "label", "first_seen", "last_seen"]
        search_fields = ["user__email", "label"]
        date_hierarchy = "last_seen"

    @admin.register(ProcessedWebhookEvent)
    class ProcessedWebhookEventAdmin(ReadOnlyAdmin):
        """Payment-provider events already handled (stops double processing)."""

        search_fields = ["event_key"]
        date_hierarchy = "processed_at"


_register_monitoring()

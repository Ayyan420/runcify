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

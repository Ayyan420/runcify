from django.contrib import admin

from notifications.models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["project", "kind", "severity", "title", "read_at", "created_at"]
    list_filter = ["kind", "severity"]
    search_fields = ["project__name", "title"]
    readonly_fields = [f.name for f in Notification._meta.fields]

    def has_add_permission(self, request):
        # Every notification comes from a real triggered event
        # (environments/tasks.py, billing/tasks.py) -- an operator
        # shouldn't hand-fabricate one that looks like it came from the
        # system.
        return False

    def has_change_permission(self, request, obj=None):
        return False

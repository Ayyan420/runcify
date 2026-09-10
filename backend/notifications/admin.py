from django.contrib import admin

from notifications.models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    """
    Automated notifications (backup_failed, deployment_failed, trial_ending,
    subscription_past_due/expired) come from real triggers in environments/
    tasks.py, billing/tasks.py, and billing/webhooks.py -- those stay
    read-only here so nobody hand-edits a row to look like a system event
    that didn't happen. Adding a new row here is the operator's own real
    channel to a project's dashboard (kind="operator_message" always,
    forced in save_model below) -- e.g. "we're doing maintenance tonight,"
    "please update your payment method," anything not covered by an
    automated trigger.
    """

    list_display = ["project", "kind", "severity", "title", "read_at", "created_at"]
    list_filter = ["kind", "severity"]
    search_fields = ["project__name", "title"]
    autocomplete_fields = ["project"]

    def get_fields(self, request, obj=None):
        if obj is None:
            return ["project", "severity", "title", "message"]
        return [f.name for f in Notification._meta.fields]

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return []
        return [f.name for f in Notification._meta.fields]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.kind = "operator_message"
        super().save_model(request, obj, form, change)

    def has_add_permission(self, request):
        return True

    def has_change_permission(self, request, obj=None):
        return False

from django import forms
from django.contrib import admin, messages
from django.shortcuts import redirect, render
from django.urls import path
from unfold.widgets import UnfoldAdminSelectWidget, UnfoldAdminTextareaWidget, UnfoldAdminTextInputWidget

from audit.models import record
from billing.models import Plan
from notifications.models import Broadcast, EmailLog, Notification
from notifications.utils import notify_project
from projects.models import Project


class BroadcastNotificationForm(forms.Form):
    # Plain form (not tied to the Notification model, since it fans out to
    # many rows) -- Unfold's own widgets are used explicitly so this page
    # renders with the same input styling as the rest of the Ops Panel
    # instead of unstyled browser-default form controls.
    plan = forms.ModelChoiceField(
        queryset=Plan.objects.all(), required=False, empty_label="All plans (every active project)",
        widget=UnfoldAdminSelectWidget,
    )
    severity = forms.ChoiceField(choices=Notification.SEVERITY_CHOICES, initial="info", widget=UnfoldAdminSelectWidget)
    title = forms.CharField(max_length=200, widget=UnfoldAdminTextInputWidget)
    message = forms.CharField(required=False, widget=UnfoldAdminTextareaWidget)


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
        if not change:
            record("notification.sent", obj, actor=request.user, project_id=str(obj.project_id), title=obj.title)

    def has_add_permission(self, request):
        return True

    def has_change_permission(self, request, obj=None):
        return False

    # Sending one message at a time (the add form above) covers a single
    # project. This adds the other real operator need the user asked for:
    # "send to a specific project, everyone on a plan, or all projects" --
    # a broadcast that fans the same operator_message out to a chosen set
    # of active projects at once (e.g. platform-wide maintenance, or a
    # notice only relevant to one plan tier), without an operator having
    # to click through every project by hand.
    def get_urls(self):
        return [
            path("broadcast/", self.admin_site.admin_view(self.broadcast_view), name="notifications_notification_broadcast"),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["broadcast_url"] = "broadcast/"
        return super().changelist_view(request, extra_context=extra_context)

    def broadcast_view(self, request):
        all_projects = Project.objects.alive()
        if request.method == "POST":
            form = BroadcastNotificationForm(request.POST)
            if form.is_valid():
                plan = form.cleaned_data["plan"]
                projects = all_projects.filter(subscription__plan=plan) if plan else all_projects
                count = 0
                for project in projects:
                    notify_project(
                        project,
                        "operator_message",
                        form.cleaned_data["title"],
                        form.cleaned_data["message"],
                        severity=form.cleaned_data["severity"],
                    )
                    record(
                        "notification.broadcast_sent", project, actor=request.user,
                        title=form.cleaned_data["title"], severity=form.cleaned_data["severity"],
                        plan_id=str(plan.id) if plan else None,
                    )
                    count += 1
                scope = f"plan \"{plan.name}\"" if plan else "every active project"
                self.message_user(request, f"Sent to {count} project{'s' if count != 1 else ''} ({scope}).", messages.SUCCESS)
                return redirect("admin:notifications_notification_changelist")
        else:
            form = BroadcastNotificationForm()
        context = {
            **self.admin_site.each_context(request),
            "title": "Broadcast a message to every project",
            "form": form,
            "project_count": all_projects.count(),
            "opts": self.model._meta,
        }
        return render(request, "admin/notifications/notification/broadcast.html", context)


@admin.register(EmailLog)
class EmailLogAdmin(admin.ModelAdmin):
    """Every e-mail the platform sent or tried to send. Read only; bodies are not kept."""

    list_display = ["created_at", "to_email", "subject", "outcome", "attachments", "error"]
    list_filter = ["outcome", "created_at"]
    search_fields = ["to_email", "subject", "error"]
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Broadcast)
class BroadcastAdmin(admin.ModelAdmin):
    """What staff sent to many people at once, to whom and with what result. Read only."""

    list_display = ["created_at", "title", "audience", "level", "people", "bells", "emailed", "email_failed", "created_by"]
    list_filter = ["audience", "level", "created_at"]
    search_fields = ["title", "body"]
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

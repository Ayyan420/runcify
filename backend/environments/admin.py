from django.contrib import admin

from environments.models import BackupAccessRequest, BackupGrant, BackupRecord, Deployment, Domain, Environment, Secret


@admin.register(Environment)
class EnvironmentAdmin(admin.ModelAdmin):
    list_display = ["project", "kind", "branch", "status", "server", "db_ref", "created_at"]
    list_filter = ["kind", "status", "server"]
    search_fields = ["project__name", "branch"]
    exclude = ["db_url"]


@admin.register(Deployment)
class DeploymentAdmin(admin.ModelAdmin):
    list_display = ["environment", "git_commit_sha", "status", "triggered_by", "started_at", "finished_at"]
    list_filter = ["status", "triggered_by"]
    readonly_fields = [f.name for f in Deployment._meta.fields]  # append-only, see data model doc

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Domain)
class DomainAdmin(admin.ModelAdmin):
    list_display = ["hostname", "environment", "kind", "ssl_source", "ssl_status"]
    list_filter = ["kind", "ssl_source", "ssl_status"]
    # Never surface the private key in Django Admin -- same rule as
    # Secret.value (docs/dev/08-security-model.md).
    exclude = ["custom_certificate_pem", "custom_private_key_pem"]


@admin.register(Secret)
class SecretAdmin(admin.ModelAdmin):
    # Never list/display `value` -- docs/dev/08-security-model.md: "never
    # logged, never returned in plaintext by any API except the write call."
    list_display = ["environment", "key", "created_at"]
    search_fields = ["key", "environment__project__name"]  # names only, never values
    exclude = ["value"]


@admin.register(BackupRecord)
class BackupRecordAdmin(admin.ModelAdmin):
    search_fields = ["environment__project__name", "storage_key"]
    list_display = ["environment", "kind", "size_bytes", "verified_restored_at", "created_at"]
    list_filter = ["kind"]


@admin.register(BackupGrant)
class BackupGrantAdmin(admin.ModelAdmin):
    """Give one person access to a project's hidden backups: leave Backup empty for all of them, or pick one."""

    list_display = ["user", "project", "backup", "expires_at", "revoked", "created_at"]
    list_filter = ["revoked"]
    search_fields = ["user__email", "project__name"]
    autocomplete_fields = ["project", "user", "backup"]
    fields = ["project", "user", "backup", "note", "expires_at", "revoked"]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.granted_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(BackupAccessRequest)
class BackupAccessRequestAdmin(admin.ModelAdmin):
    """A customer asked to see hidden backups. Write a reply, pick a status, save: they are told by bell and email.
    'Give all backups' also creates the access for them."""

    list_display = ["project", "requested_by", "status", "created_at", "handled_by"]
    list_filter = ["status"]
    search_fields = ["project__name", "requested_by__email", "message"]
    readonly_fields = ["project", "requested_by", "message", "handled_by", "handled_at"]
    fields = ["project", "requested_by", "message", "status", "reply", "handled_by", "handled_at"]
    actions = ["give_all_backups"]

    def has_add_permission(self, request):
        return False

    def save_model(self, request, obj, form, change):
        from django.utils import timezone

        super().save_model(request, obj, form, change)
        if change and "reply" in form.changed_data and obj.reply.strip():
            obj.handled_by, obj.handled_at = request.user, timezone.now()
            obj.save(update_fields=["handled_by", "handled_at"])
            _tell_requester(obj)

    @admin.action(description="Give them all backups of the project (30 days) and reply")
    def give_all_backups(self, request, queryset):
        from datetime import timedelta

        from django.utils import timezone

        for req in queryset.filter(status="pending"):
            BackupGrant.objects.filter(project=req.project, user=req.requested_by, backup__isnull=True, revoked=False).update(revoked=True)
            BackupGrant.objects.create(project=req.project, user=req.requested_by, granted_by=request.user, note="Request answered", expires_at=timezone.now() + timedelta(days=30))
            req.status, req.handled_by, req.handled_at = "granted", request.user, timezone.now()
            req.reply = req.reply or "You now have access to all backups of this project for 30 days."
            req.save()
            _tell_requester(req)
        self.message_user(request, "Access given and the people told.")


def _tell_requester(req):
    from branding.email_delivery import send_platform_email
    from notifications.utils import notify_project

    notify_project(req.project, "operator_message", f"Backups of {req.project.name}: we replied", req.reply[:280], "info")
    if req.requested_by.email:
        send_platform_email(req.requested_by.email, f"Your backup request for {req.project.name}", req.reply)

from django.contrib import admin

from environments.models import BackupRecord, Deployment, Domain, Environment, Secret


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
    exclude = ["value"]


@admin.register(BackupRecord)
class BackupRecordAdmin(admin.ModelAdmin):
    list_display = ["environment", "kind", "size_bytes", "verified_restored_at", "created_at"]
    list_filter = ["kind"]

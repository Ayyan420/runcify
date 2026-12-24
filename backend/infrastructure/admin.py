from django.contrib import admin, messages
from django.urls import path, reverse

from core.admin_widgets import admin_button
from infrastructure.models import BackupStorage, CloudProviderAccount, DeploymentRegion, DnsProvider, EnterpriseSource, IntegrationCredential, ManagedDnsRecord, Server, ServerProvisionRequest, ServerSnapshot
from infrastructure.views import ServerMonitorView


@admin.register(Server)
class ServerAdmin(admin.ModelAdmin):
    list_display = [
        "name", "provider", "region", "status", "is_draining", "is_dedicated",
        "total_cpu", "total_ram_mb", "free_ram_display", "command_runner", "monthly_cost_cents",
        "monitor_link",
    ]
    list_filter = ["provider", "status", "is_dedicated", "command_runner"]
    search_fields = ["name", "hostname_or_ip", "region"]
    # A plain FK <select> renders Django's default add/change/delete/view
    # icon stack next to it -- unstyled by Unfold (confirmed: no CSS rule
    # targets it), so it shows as raw, oversized, vertically-stacked
    # icons. autocomplete_fields swaps it for Unfold's own select2-style
    # widget instead, which sidesteps that broken look entirely and scales
    # better once there are many workspaces.
    autocomplete_fields = ["dedicated_to_workspace"]
    actions = ["take_snapshot", "drain", "resume"]
    fieldsets = [
        (None, {"fields": ["name", "provider", "region", "hostname_or_ip", "status"]}),
        ("Capacity", {"fields": ["total_cpu", "total_ram_mb", "total_disk_gb", "monthly_cost_cents"]}),
        ("Placement", {"fields": ["is_dedicated", "dedicated_to_workspace", "tags", "deployment_engine_ref"]}),
        ("Internal command runner", {"fields": ["command_runner", "ssh_user", "ssh_port", "ssh_key_path"]}),
    ]

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        # autocomplete_fields alone still leaves Django's own
        # add/change/delete/view icon stack attached to the widget below
        # it -- Unfold has no CSS rule for those at all, so they render as
        # raw, unstyled, vertically-stacked icons. The wrapping that adds
        # those icons happens here in formfield_for_dbfield (it wraps
        # whatever formfield_for_foreignkey returns), not in
        # formfield_for_foreignkey itself -- overriding that instead has
        # no effect, since Django re-wraps the widget fresh afterward
        # using its own permission-derived kwargs regardless.
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "dedicated_to_workspace" and hasattr(formfield.widget, "can_add_related"):
            formfield.widget.can_add_related = False
            formfield.widget.can_change_related = False
            formfield.widget.can_delete_related = False
            formfield.widget.can_view_related = False
        return formfield

    @admin.action(description="Drain: stop placing NEW environments here (running ones are untouched)")
    def drain(self, request, queryset):
        n = queryset.update(is_draining=True)
        self.message_user(request, f"{n} server(s) drained. New environments go elsewhere.")

    @admin.action(description="Resume: allow new environments here again")
    def resume(self, request, queryset):
        n = queryset.update(is_draining=False)
        self.message_user(request, f"{n} server(s) accept new environments again.")

    @admin.action(description="Install or repair the web proxy (SSH servers): without it nobody can open an app there")
    def set_up_proxy(self, request, queryset):
        from django.contrib import messages

        from infrastructure.tasks import install_server_proxy

        for server in queryset:
            if server.command_runner != "ssh_docker" or not server.ssh_user:
                self.message_user(request, f"{server.name}: only for servers that are reached over SSH.", messages.WARNING)
                continue
            install_server_proxy.delay(str(server.pk))
            self.message_user(request, f"{server.name}: started. The result is in the audit log.", messages.SUCCESS)

    @admin.action(description="Take a whole-server snapshot (cloud-provisioned servers)")
    def take_snapshot(self, request, queryset):
        from django.contrib import messages
        from django.utils import timezone

        from infrastructure.tasks import take_server_snapshot

        for server in queryset:
            req = getattr(server, "provision_request", None)
            if not req or not req.instance_id:
                self.message_user(request, f"{server.name}: not created through cloud provisioning, so take its snapshot at your provider.", messages.WARNING)
                continue
            snap = ServerSnapshot.objects.create(server=server, label=f"{server.name}-{timezone.now():%Y%m%d-%H%M}")
            take_server_snapshot.delay(str(snap.pk))
            self.message_user(request, f"Snapshot of {server.name} started. Follow it under Server snapshots.", messages.SUCCESS)

    @admin.display(description="Free RAM (MB)")
    def free_ram_display(self, obj):
        return obj.free_ram_mb()

    @admin.display(description="Monitor")
    def monitor_link(self, obj):
        url = reverse("admin:infrastructure_server_monitor", args=[obj.pk])
        return admin_button(url, "Monitor", icon="monitor_heart")

    def get_urls(self):
        return [
            path(
                "<path:object_id>/monitor/",
                self.admin_site.admin_view(ServerMonitorView.as_view(model_admin=self)),
                name="infrastructure_server_monitor",
            ),
        ] + super().get_urls()


@admin.register(BackupStorage)
class BackupStorageAdmin(admin.ModelAdmin):
    """Extra places for a copy of every backup. Test one before relying on it."""

    list_display = ["name", "kind", "is_active", "last_ok_at", "last_error"]
    list_filter = ["kind", "is_active"]
    actions = ["test"]
    readonly_fields = ["last_ok_at", "last_error"]
    SECRETS = ["password", "private_key", "secret_access_key", "refresh_token"]
    fieldsets = [
        (None, {"fields": ["name", "kind", "is_active", "last_ok_at", "last_error"], "description": "Backups are encrypted before they leave this server. Save, then choose Test in the list."}),
        ("Another server (SFTP), or a folder", {"fields": ["directory", "host", "port", "username", "password", "private_key", "host_key"]}),
        ("S3 or Google Drive", {"fields": ["bucket", "region", "endpoint_url", "access_key_id", "secret_access_key", "refresh_token", "folder_id"]}),
    ]

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name in self.SECRETS:
            from django import forms

            field.widget = forms.Textarea(attrs={"rows": 3, "placeholder": "Saved values are not shown"}) if db_field.name == "private_key" else forms.PasswordInput(render_value=False)
            field.help_text += " Leave it empty to keep the one that is saved."
        return field

    def get_changeform_initial_data(self, request):
        return {"is_active": True, "port": 22}

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        secrets = self.SECRETS

        class Quiet(form):
            def __init__(self, *args, **kw):
                super().__init__(*args, **kw)
                for name in secrets:
                    if name in self.initial:
                        self.initial[name] = ""  # a saved secret never goes back to the browser

        return Quiet

    def save_model(self, request, obj, form, change):
        if change:
            saved = BackupStorage.objects.get(pk=obj.pk)
            for name in self.SECRETS:
                if not form.cleaned_data.get(name):
                    setattr(obj, name, getattr(saved, name))
        super().save_model(request, obj, form, change)

    @admin.action(description="Test: write, read back and remove a small file")
    def test(self, request, queryset):
        from environments.backup_storage import BackupStorageError, try_storage
        from environments.tasks import note_storage

        for place in queryset:
            try:
                try_storage(place)
            except BackupStorageError as exc:
                place.refresh_from_db()
                place.last_error = str(exc)[:300]
                place.save(update_fields=["last_error"])
                self.message_user(request, str(exc), messages.ERROR)
            else:
                place.refresh_from_db()
                note_storage(place, "")
                self.message_user(request, f"{place.name} works.", messages.SUCCESS)


@admin.register(CloudProviderAccount)
class CloudProviderAccountAdmin(admin.ModelAdmin):
    list_display = ["name", "provider", "is_active", "credential_secret_ref"]
    list_filter = ["provider", "is_active"]
    search_fields = ["name", "credential_secret_ref"]


@admin.register(DeploymentRegion)
class DeploymentRegionAdmin(admin.ModelAdmin):
    list_display = ["label", "code", "provider_account", "provider_region", "monthly_adjustment_cents", "is_active"]
    list_filter = ["is_active", "provider_account__provider"]
    search_fields = ["label", "code", "provider_region"]


@admin.register(IntegrationCredential)
class IntegrationCredentialAdmin(admin.ModelAdmin):
    list_display = ["service", "name", "key", "is_active", "created_at"]
    list_filter = ["service", "is_active"]
    search_fields = ["name", "key", "notes"]



@admin.register(ServerProvisionRequest)
class ServerProvisionRequestAdmin(admin.ModelAdmin):
    """Add a request to create a cloud server. Needs ALLOW_CLOUD_PROVISIONING=True and a worker running."""

    list_display = ["name", "project", "account", "region", "plan_type", "status", "server", "created_at"]
    list_filter = ["status", "account"]
    readonly_fields = ["project", "status", "detail", "instance_id", "server"]
    fields = ["project", "account", "name", "region", "region_code", "plan_type", "status", "detail", "instance_id", "server"]
    actions = ["destroy_selected"]

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (["account", "name", "region", "region_code", "plan_type"] if obj else [])

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            from django.contrib import messages

            from infrastructure.tasks import provision_server

            provision_server.delay(str(obj.pk))
            messages.info(request, "Provisioning started. Refresh this list to follow it; it takes a few minutes.")

    @admin.action(description="Destroy the cloud server (refused while customers run on it)")
    def destroy_selected(self, request, queryset):
        from django.contrib import messages

        from infrastructure import cloud

        for req in queryset.filter(status__in=["ready", "failed"]):
            try:
                cloud.destroy(req)
                self.message_user(request, f"Destroyed {req.name}.", messages.SUCCESS)
            except Exception as exc:
                self.message_user(request, f"{req.name}: {exc}", messages.ERROR)


@admin.register(ServerSnapshot)
class ServerSnapshotAdmin(admin.ModelAdmin):
    """Whole-server images at your cloud provider. Start one from Servers > 'Take a whole-server snapshot'."""

    list_display = ["label", "server", "status", "created_at", "detail"]
    list_filter = ["status", "server"]
    readonly_fields = ["server", "label", "provider_ref", "status", "detail", "created_at"]
    fields = readonly_fields
    actions = ["refresh_status", "delete_at_provider"]

    def has_add_permission(self, request):
        return False

    @admin.action(description="Check progress now")
    def refresh_status(self, request, queryset):
        from infrastructure import cloud

        for snap in queryset.filter(status="creating"):
            try:
                self.message_user(request, f"{snap.label}: {cloud.refresh_snapshot(snap)}")
            except Exception as exc:  # noqa: BLE001
                self.message_user(request, f"{snap.label}: {exc}", messages.ERROR)

    @admin.action(description="Delete at the provider (stops its storage cost)")
    def delete_at_provider(self, request, queryset):
        from infrastructure import cloud

        for snap in queryset.exclude(status="deleted"):
            try:
                cloud.delete_snapshot(snap)
                self.message_user(request, f"Deleted {snap.label}.", messages.SUCCESS)
            except Exception as exc:  # noqa: BLE001
                self.message_user(request, f"{snap.label}: {exc}", messages.ERROR)


@admin.register(EnterpriseSource)
class EnterpriseSourceAdmin(admin.ModelAdmin):
    """One row. Where Odoo Enterprise addons are fetched from when a customer picks the Enterprise edition."""

    list_display = ["__str__", "repo", "last_test_at"]
    fields = ["mode", "repo", "branch_pattern", "token", "last_test_at", "last_test_result"]
    readonly_fields = ["last_test_at", "last_test_result"]
    actions = ["test_connection"]

    def has_add_permission(self, request):
        return not EnterpriseSource.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="Test the connection (every Odoo version)")
    def test_connection(self, request, queryset):
        from infrastructure import enterprise

        for src in queryset:
            self.message_user(request, " | ".join(enterprise.test_source(src)))


@admin.register(DnsProvider)
class DnsProviderAdmin(admin.ModelAdmin):
    """One row. Fill in the domain and token, switch it on, then use 'Test connection'."""

    list_display = ["__str__", "enabled", "last_ok_at", "last_error"]
    fields = ["provider", "zone", "api_token", "enabled", "last_ok_at", "last_error"]
    readonly_fields = ["last_ok_at", "last_error"]
    actions = ["test_connection"]

    def has_add_permission(self, request):
        return not DnsProvider.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="Test connection")
    def test_connection(self, request, queryset):
        from django.contrib import messages

        from infrastructure import dns

        for d in queryset:
            try:
                n = dns.check(d)
                self.message_user(request, f"{d}: connected ({n} records seen).", messages.SUCCESS)
            except dns.DnsError as exc:
                self.message_user(request, f"{d}: {exc}", messages.ERROR)


@admin.register(ManagedDnsRecord)
class ManagedDnsRecordAdmin(admin.ModelAdmin):
    """Read-only list of the address records the platform created at your DNS host."""

    list_display = ["fqdn", "content", "updated_at"]
    search_fields = ["fqdn", "content"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

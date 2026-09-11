from django.contrib import admin
from django.urls import path, reverse

from core.admin_widgets import admin_button
from infrastructure.models import CloudProviderAccount, DeploymentRegion, IntegrationCredential, Server
from infrastructure.views import ServerMonitorView


@admin.register(Server)
class ServerAdmin(admin.ModelAdmin):
    list_display = [
        "name", "provider", "region", "status", "is_dedicated",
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

from django.contrib import admin

from projects.models import CustomRole, GitHubInstallation, Project, ProjectInvitation, ProjectMember, ProjectRuntimeConfig


class GitHubInstallationInline(admin.StackedInline):
    model = GitHubInstallation
    extra = 0


class ProjectRuntimeConfigInline(admin.StackedInline):
    model = ProjectRuntimeConfig
    extra = 0
    fieldsets = [
        ("Build and runtime", {"fields": ["root_directory", "install_command", "build_command", "start_command", "output_directory", "app_port", "health_check_path"]}),
        ("Processes", {"fields": ["migration_command", "worker_command", "scheduler_command"]}),
        ("Dockerfile", {"fields": ["dockerfile_path", "build_context"]}),
        ("Odoo", {"fields": ["odoo_addons_paths", "odoo_update_policy", "odoo_modules"]}),
    ]


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ["name", "workspace", "stack", "stack_version", "edition", "database", "created_at", "deleted_at"]
    list_filter = ["stack", "edition", "database", "deleted_at"]
    search_fields = ["name", "workspace__name"]
    inlines = [GitHubInstallationInline, ProjectRuntimeConfigInline]

    def has_delete_permission(self, request, obj=None):
        """Only the records would go: the apps would run on and the card would still be charged. Delete a project in the Console, which ends both."""
        return False


@admin.register(CustomRole)
class CustomRoleAdmin(admin.ModelAdmin):
    list_display = ["name", "workspace", "base_role", "production_access"]
    list_filter = ["base_role", "production_access"]
    search_fields = ["name", "workspace__name", "description"]


@admin.register(ProjectMember)
class ProjectMemberAdmin(admin.ModelAdmin):
    list_display = ["project", "user", "role", "created_at"]
    list_filter = ["role"]
    search_fields = ["project__name", "user__email"]


@admin.register(ProjectInvitation)
class ProjectInvitationAdmin(admin.ModelAdmin):
    list_display = ["project", "email", "role", "invited_by", "expires_at", "accepted_at"]
    list_filter = ["role", "accepted_at"]
    search_fields = ["project__name", "email", "invited_by__email"]


class DeletedProject(Project):
    class Meta:
        proxy = True
        verbose_name = "Deleted project"
        verbose_name_plural = "Deleted projects"


@admin.register(DeletedProject)
class DeletedProjectAdmin(admin.ModelAdmin):
    """Projects customers deleted. They are kept (soft deleted) so you can answer "where did my project go?". Read only."""

    list_display = ["name", "workspace", "stack", "stack_version", "deleted_at", "created_at"]
    search_fields = ["name", "workspace__name", "workspace__owner__email"]
    date_hierarchy = "deleted_at"

    def get_queryset(self, request):
        return Project.objects.filter(deleted_at__isnull=False)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

from django.contrib import admin

from projects.models import GitHubInstallation, Project, ProjectInvitation, ProjectMember, ProjectRuntimeConfig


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
    list_display = ["name", "workspace", "stack", "stack_version", "database", "created_at", "deleted_at"]
    list_filter = ["stack", "database", "deleted_at"]
    search_fields = ["name", "workspace__name"]
    inlines = [GitHubInstallationInline, ProjectRuntimeConfigInline]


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

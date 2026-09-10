from django.contrib import admin

from github_integration.models import GitHubInstallationLink


@admin.register(GitHubInstallationLink)
class GitHubInstallationLinkAdmin(admin.ModelAdmin):
    list_display = ("user", "installation_id", "created_at")
    search_fields = ("user__email", "installation_id")

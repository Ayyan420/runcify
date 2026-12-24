from django.contrib import admin

from github_integration.models import GitHubInstallationLink


@admin.register(GitHubInstallationLink)
class GitHubInstallationLinkAdmin(admin.ModelAdmin):
    list_display = ("user", "account", "installation_id", "verified_at")
    search_fields = ("user__email", "account", "installation_id")
    readonly_fields = ("user", "installation_id", "account", "all_repos", "repos", "verified_at")

    def has_add_permission(self, request):  # only GitHub's own answer makes one (github_integration/access.py)
        return False

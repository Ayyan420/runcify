from django.conf import settings
from django.db import models


class GitHubInstallationLink(models.Model):
    """
    Records which platform user completed the GitHub App install flow for a
    given installation_id, per GitHubCallbackView. installation_id is a
    GitHub-assigned identifier, not a secret, so every endpoint that accepts
    one as a client-supplied query/body param (GitHubReposView) must check
    it against this table before using it -- otherwise any authenticated
    user on the platform could pass another customer's installation_id and
    read their connected repos.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="github_installation_links")
    installation_id = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "installation_id")
        verbose_name = "GitHub installation link"
        verbose_name_plural = "GitHub installation links"

    def __str__(self):
        return f"{self.user_id}:{self.installation_id}"

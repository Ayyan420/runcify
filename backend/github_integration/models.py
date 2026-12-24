from django.conf import settings
from django.db import models


class GitHubInstallationLink(models.Model):
    """
    What one person may use of one installation of the GitHub App. An installation id is not a secret (it is a number anyone can guess), so nothing
    a browser sends about it is believed: rows are written only by access.connect(), from GitHub's own answer about that signed-in person.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="github_installation_links")
    installation_id = models.CharField(max_length=100)
    account = models.CharField(max_length=100, blank=True, help_text="The GitHub account or organization it is installed on.")
    all_repos = models.BooleanField(default=False, help_text="On the person's own account: every repository of it. Otherwise only the ones listed below.")
    repos = models.JSONField(default=list, blank=True, help_text="Repositories GitHub said this person may open, when they connected.")
    verified_at = models.DateTimeField(null=True, blank=True, help_text="When GitHub confirmed it. Empty = not confirmed, so it cannot be used.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "installation_id")
        verbose_name = "GitHub installation link"
        verbose_name_plural = "GitHub installation links"

    def __str__(self):
        return f"{self.user_id}:{self.installation_id}"

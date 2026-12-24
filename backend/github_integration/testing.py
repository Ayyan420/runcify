"""For tests: what a person has after connecting GitHub."""
from django.utils import timezone

from github_integration.models import GitHubInstallationLink


def connected(user, installation_id: str, account: str):
    return GitHubInstallationLink.objects.create(user=user, installation_id=installation_id, account=account, all_repos=True, verified_at=timezone.now())

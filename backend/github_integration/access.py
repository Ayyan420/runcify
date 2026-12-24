"""Which GitHub installations and repositories a person may use here.

The App's own token can read every repository of an installation, whoever asks. So before it is used for a person, GitHub is asked what that person
may open, with their own sign-in. Without this, one customer could deploy another customer's private code by sending its installation id."""

import secrets

from django.core.cache import cache
from django.utils import timezone

from github_integration import client
from github_integration.models import GitHubInstallationLink

STATE_SECONDS = 1800


def new_state(user) -> str:
    """Goes to GitHub and comes back, so that a link sent by someone else cannot connect their GitHub account to this person's."""
    state = secrets.token_urlsafe(24)
    cache.set(f"gh-connect-state:{state}", str(user.pk), STATE_SECONDS)
    return state


def take_state(user, state: str) -> bool:
    key = f"gh-connect-state:{state}"
    good = bool(state) and cache.get(key) == str(user.pk)
    if good:
        cache.delete(key)
    return good


def connect(user, token: str) -> list[GitHubInstallationLink]:
    """Replaces what we knew about this person by what GitHub says now."""
    me, links = client.whoami(token), []
    for item in client.user_installations(token):
        own = item["account_id"] == me["id"]
        link, _ = GitHubInstallationLink.objects.update_or_create(
            user=user, installation_id=item["id"],
            defaults={"account": item["account"], "all_repos": own, "repos": [] if own else client.user_installation_repos(token, item["id"]), "verified_at": timezone.now()},
        )
        links.append(link)
    GitHubInstallationLink.objects.filter(user=user).exclude(pk__in=[link.pk for link in links]).delete()  # access that ended at GitHub ends here
    return links


def links_of(user):
    return GitHubInstallationLink.objects.filter(user=user, verified_at__isnull=False)


def _allowed(link, repo: str) -> bool:
    if link.all_repos:  # the App's token decides which of the account's repositories it reaches
        return repo.split("/")[0].lower() == link.account.lower()
    return repo.lower() in {r.lower() for r in link.repos}


def may_use(user, installation_id: str, repo: str) -> bool:
    if user.is_superuser:
        return True
    if any(_allowed(link, repo) for link in links_of(user).filter(installation_id=installation_id)):
        return True
    # Someone who runs a project may start another one from the same repository (Clone).
    from projects.models import ProjectMember
    from projects.roles import ADMIN_ROLES

    return ProjectMember.objects.filter(user=user, role__in=ADMIN_ROLES, project__deleted_at__isnull=True,
                                        project__github_installation__installation_id=installation_id, project__github_installation__repo_full_name__iexact=repo).exists()


def visible_repos(user, installation_id: str) -> list[dict] | None:
    """None when this installation is not theirs."""
    link = links_of(user).filter(installation_id=installation_id).first()
    if not link and not user.is_superuser:
        return None
    found = client.list_installation_repos(installation_id)
    return found if user.is_superuser else [r for r in found if _allowed(link, r["full_name"])]


def created_repo(user, repo: str) -> str:
    """After this person made a repository: the installation that reaches it, or "" when the App is not installed on that account."""
    found = client.repo_installation(repo)
    if not found:
        return ""
    link, _ = GitHubInstallationLink.objects.get_or_create(user=user, installation_id=found["id"], defaults={"account": found["account"], "verified_at": timezone.now()})
    if not _allowed(link, repo):
        link.repos = [*link.repos, repo]
        link.account, link.verified_at = found["account"], timezone.now()
        link.save(update_fields=["repos", "account", "verified_at"])
    return link.installation_id

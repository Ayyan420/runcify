"""Keep a project's GitHub repository collaborators in step with its team.

When someone joins with a GitHub username they are invited to the repository (read access for testers and billing viewers, write access for
developers and admins); when they are removed from the team, they are taken off the repository. GitHub trouble never blocks the team change:
the member just shows "GitHub failed" and the reason is logged."""
import logging

from github_integration.client import GitHubIntegrationError, add_collaborator, remove_collaborator

logger = logging.getLogger("runcify.github")
WRITE_ROLES = {"owner", "manager", "admin", "developer"}


def _repo(project):
    gh = getattr(project, "github_installation", None)
    return (gh.installation_id, gh.repo_full_name) if gh and gh.installation_id and gh.repo_full_name else (None, None)


def invite_member(member) -> str:
    """Returns the new github_state. Never raises."""
    if not member.github_username:
        return ""
    installation_id, repo = _repo(member.project)
    if not repo:
        state = "failed"
    else:
        try:
            state = add_collaborator(installation_id=installation_id, repo_full_name=repo, username=member.github_username,
                                     permission="push" if member.role in WRITE_ROLES else "pull")
        except (GitHubIntegrationError, OSError) as exc:
            logger.warning("github invite failed for %s on %s: %s", member.github_username, repo, exc)
            state = "failed"
    member.github_state = state
    member.save(update_fields=["github_state"])
    return state


def remove_member(member) -> str:
    """Take the member off the repository. Returns 'removed', 'not_found', 'failed' or '' when they were never on GitHub. Never raises."""
    if not member.github_username:
        return ""
    installation_id, repo = _repo(member.project)
    if not repo:
        return "failed"
    try:
        return remove_collaborator(installation_id=installation_id, repo_full_name=repo, username=member.github_username)
    except (GitHubIntegrationError, OSError) as exc:
        logger.warning("github removal failed for %s on %s: %s", member.github_username, repo, exc)
        return "failed"

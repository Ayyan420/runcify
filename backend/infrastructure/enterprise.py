"""Odoo Enterprise source: which repository and token a project builds from, and a check that the repository can be read.

The addons are fetched at build time (deployment_engine/docker_engine.py) and added to the app image. A token is only ever sent in an
HTTP header of one git call, never on a command line, in a log or into an image."""
import re

import requests
from django.utils import timezone

from infrastructure.models import EnterpriseSource

SAFE_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SAFE_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,98}$")


def version_branch(project) -> str:
    major = "".join(ch for ch in (project.stack_version or "") if ch.isdigit() or ch == ".").split(".")[0] or "17"
    return f"{major}.0"


def source_for(project):
    """{'repo','token','branch','own'} for this project, or None when no Enterprise source can serve it."""
    src = EnterpriseSource.get()
    version = version_branch(project)
    if project.enterprise_repo and project.enterprise_token and src.mode in ("customer", "both"):
        return {"repo": project.enterprise_repo, "token": project.enterprise_token, "branch": project.enterprise_branch or version, "own": True}
    if src.mode in ("platform", "both") and src.repo and src.token:
        return {"repo": src.repo, "token": src.token, "branch": src.branch_pattern.replace("{version}", version), "own": False}
    return None


def availability() -> dict:
    """What a customer may choose: can the platform serve Enterprise, and may they bring their own repository."""
    src = EnterpriseSource.get()
    return {"platform": src.mode in ("platform", "both") and bool(src.repo and src.token), "own_allowed": src.mode in ("customer", "both")}


def _get(repo, token, path):
    return requests.get(f"https://api.github.com/repos/{repo}{path}", timeout=15,
                        headers={"Accept": "application/vnd.github+json", "User-Agent": "runcify", **({"Authorization": f"Bearer {token}"} if token else {})})


def check_branch(repo: str, token: str, branch: str):
    """(ok, plain words): the branch exists and holds the Enterprise web client (web_enterprise) at its root."""
    if not SAFE_REPO.match(repo or "") or not SAFE_BRANCH.match(branch or ""):
        return False, "that repository or branch name is not valid"
    try:
        r = _get(repo, token, f"/branches/{branch}")
        if r.status_code in (401, 403):
            return False, "the token was refused (missing, expired, no access to this repository, or no read permission on contents)"
        if r.status_code == 404:
            return False, "no such branch (or the repository is private and the token cannot see it)"
        if r.status_code != 200:
            return False, f"GitHub answered {r.status_code}"
        if _get(repo, token, f"/contents/web_enterprise?ref={branch}").status_code != 200:
            return False, "the branch has no web_enterprise folder at its root: the Enterprise modules must sit directly at the root of the branch"
        return True, "ok"
    except requests.RequestException:
        return False, "GitHub could not be reached"


def test_source(src=None, versions=("17.0", "18.0", "19.0", "20.0")):
    """Checks every Odoo version against the platform repository, stores the result lines and returns them."""
    src = src or EnterpriseSource.get()
    lines = []
    if not (src.repo and src.token):
        lines.append("Set the repository and token first.")
    else:
        for v in versions:
            ok, msg = check_branch(src.repo, src.token, src.branch_pattern.replace("{version}", v))
            lines.append(f"{v}: {'ok' if ok else msg}")
    src.last_test_at, src.last_test_result = timezone.now(), "\n".join(lines)
    src.save(update_fields=["last_test_at", "last_test_result"])
    return lines

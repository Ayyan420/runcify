import time

import jwt
import requests as _requests
from django.conf import settings


class GitHubIntegrationError(Exception):
    pass


class _Http:
    """requests, but a timeout or a network failure raises GitHubIntegrationError, so callers handle one kind of error and a slow GitHub never becomes a server error."""

    def __getattr__(self, name):
        call = getattr(_requests, name)

        def wrapped(*args, **kwargs):
            try:
                return call(*args, **kwargs)
            except _requests.RequestException as exc:
                raise GitHubIntegrationError(f"GitHub could not be reached ({type(exc).__name__}). Try again in a moment.") from exc

        return wrapped


requests = _Http()


def _private_key():
    key = settings.GITHUB_APP_PRIVATE_KEY
    if "\\n" in key:
        key = key.replace("\\n", "\n")
    return key


def app_jwt():
    if not settings.GITHUB_APP_ID or not settings.GITHUB_APP_PRIVATE_KEY:
        raise GitHubIntegrationError("GitHub App ID/private key are not configured.")
    now = int(time.time())
    payload = {
        "iat": now - 60,
        "exp": now + 9 * 60,
        "iss": settings.GITHUB_APP_ID,
    }
    return jwt.encode(payload, _private_key(), algorithm="RS256")


def _why_refused(res) -> str:
    """What the person can do about it, put before GitHub's own words."""
    text = res.text.lower()
    if res.status_code in (403, 429) and ("rate limit" in text or res.headers.get("X-RateLimit-Remaining") == "0"):
        return "GitHub allows only so many requests per hour and the limit is used up. Try again later. "
    if "suspended" in text:
        return "The GitHub App is suspended for this account. Turn it on again in GitHub, Settings, Applications. "
    if "not accessible by integration" in text:
        return "The GitHub App is missing a permission. Accept its new permissions in GitHub, Settings, Applications. "
    if "saml" in text or "ip allow list" in text:
        return "Your GitHub organization blocks this access. An organization owner has to allow it. "
    if res.status_code == 401:
        return "GitHub no longer accepts this connection. Connect GitHub again. "
    return ""


def _github_request(method, url, *, token, **kwargs):
    res = requests.request(
        method,
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            **kwargs.pop("headers", {}),
        },
        timeout=20,
        **kwargs,
    )
    if res.status_code >= 400:
        raise GitHubIntegrationError(f"GitHub API error {res.status_code}: {_why_refused(res)}{res.text[:500]}")
    return res.json() if res.text else {}


def installation_access_token(installation_id: str):
    if not str(installation_id).isdigit():  # it becomes part of an address
        raise GitHubIntegrationError("This project is not connected to a GitHub installation.")
    data = _github_request(
        "POST",
        f"https://api.github.com/app/installations/{installation_id}/access_tokens",
        token=app_jwt(),
    )
    return data["token"]


MAX_REPO_PAGES = 20  # 2,000 repositories
COMMITS_PER_PAGE = 30


def list_installation_repos(installation_id: str):
    token, found = installation_access_token(installation_id), []
    for page in range(1, MAX_REPO_PAGES + 1):
        data = _github_request("GET", "https://api.github.com/installation/repositories", token=token, params={"per_page": 100, "page": page})
        rows = data.get("repositories", [])
        found += [{"full_name": r["full_name"], "default_branch": r.get("default_branch") or "main", "private": r.get("private", False)} for r in rows]
        if len(rows) < 100:
            break
    return found


def _commit(row: dict) -> dict:
    commit = row.get("commit") or {}
    author = commit.get("author") or {}
    return {"sha": row["sha"], "message": ((commit.get("message") or "").splitlines() or [""])[0], "author": author.get("name", ""), "url": row.get("html_url", ""), "date": author.get("date", "")}


def list_commits(*, installation_id: str, repo_full_name: str, branch: str, page: int = 1) -> list[dict]:
    rows = _github_request("GET", f"https://api.github.com/repos/{repo_full_name}/commits", token=installation_access_token(installation_id),
                           params={"sha": branch, "per_page": COMMITS_PER_PAGE, "page": page})
    return [_commit(r) for r in rows]


def get_commit(*, installation_id: str, repo_full_name: str, sha: str) -> dict:
    return _commit(_github_request("GET", f"https://api.github.com/repos/{repo_full_name}/commits/{sha}", token=installation_access_token(installation_id)))


def _all_pages(url: str, key: str, token: str) -> list[dict]:
    found = []
    for page in range(1, MAX_REPO_PAGES + 1):
        rows = _github_request("GET", url, token=token, params={"per_page": 100, "page": page}).get(key, [])
        found += rows
        if len(rows) < 100:
            break
    return found


def whoami(token: str) -> dict:
    return _github_request("GET", "https://api.github.com/user", token=token)


def user_installations(token: str) -> list[dict]:
    """The installations of this App that the signed-in person has access to."""
    return [{"id": str(i["id"]), "account": (i.get("account") or {}).get("login", ""), "account_id": (i.get("account") or {}).get("id")}
            for i in _all_pages("https://api.github.com/user/installations", "installations", token)]


def user_installation_repos(token: str, installation_id: str) -> list[str]:
    """Only the repositories this person may open themselves, not everything the App can reach."""
    return [r["full_name"] for r in _all_pages(f"https://api.github.com/user/installations/{int(installation_id)}/repositories", "repositories", token)]


def repo_installation(repo_full_name: str) -> dict | None:
    try:
        found = _github_request("GET", f"https://api.github.com/repos/{repo_full_name}/installation", token=app_jwt())
    except GitHubIntegrationError as exc:
        if "error 404" in str(exc):
            return None
        raise
    return {"id": str(found["id"]), "account": (found.get("account") or {}).get("login", "")}


def list_owners(token: str) -> list[str]:
    """Where this person can create a repository: their own account first, then their organizations."""
    me = _github_request("GET", "https://api.github.com/user", token=token)["login"]
    try:
        orgs = _github_request("GET", "https://api.github.com/user/memberships/orgs", token=token, params={"state": "active", "per_page": 100})
    except GitHubIntegrationError:
        orgs = []  # the App may not read organizations: their own account still works
    return [me, *sorted(o["organization"]["login"] for o in orgs)]


def exchange_oauth_code(code: str):
    if not settings.GITHUB_APP_CLIENT_ID or not settings.GITHUB_APP_CLIENT_SECRET:
        raise GitHubIntegrationError("GitHub OAuth client is not configured.")
    res = requests.post(
        "https://github.com/login/oauth/access_token",
        headers={"Accept": "application/json"},
        data={
            "client_id": settings.GITHUB_APP_CLIENT_ID,
            "client_secret": settings.GITHUB_APP_CLIENT_SECRET,
            "code": code,
        },
        timeout=20,
    )
    data = res.json()
    if "access_token" not in data:
        raise GitHubIntegrationError(f"GitHub OAuth exchange failed: {data}")
    return data["access_token"]


def create_repo_from_template(*, token: str, template_repo: str, repo_name: str, private: bool = True, new_owner: str = ""):
    owner, template = template_repo.split("/", 1)
    return _github_request(
        "POST",
        f"https://api.github.com/repos/{owner}/{template}/generate",
        token=token,
        json={"name": repo_name, "private": private, "include_all_branches": False, **({"owner": new_owner} if new_owner else {})},
    )


def create_branch_from_source(*, installation_id: str, repo_full_name: str, source_branch: str, new_branch: str):
    token = installation_access_token(installation_id)
    ref = _github_request(
        "GET",
        f"https://api.github.com/repos/{repo_full_name}/git/ref/heads/{source_branch}",
        token=token,
    )
    sha = ref["object"]["sha"]
    return _github_request(
        "POST",
        f"https://api.github.com/repos/{repo_full_name}/git/refs",
        token=token,
        json={"ref": f"refs/heads/{new_branch}", "sha": sha},
    )


def delete_branch(*, installation_id: str, repo_full_name: str, branch: str):
    token = installation_access_token(installation_id)
    return _github_request(
        "DELETE",
        f"https://api.github.com/repos/{repo_full_name}/git/refs/heads/{branch}",
        token=token,
    )


def merge_branch(*, installation_id: str, repo_full_name: str, base_branch: str, head_branch: str):
    token = installation_access_token(installation_id)
    return _github_request(
        "POST",
        f"https://api.github.com/repos/{repo_full_name}/merges",
        token=token,
        json={
            "base": base_branch,
            "head": head_branch,
            "commit_message": f"Merge {head_branch} into {base_branch}",
        },
    )


def rebase_branch(*, installation_id: str, repo_full_name: str, base_branch: str, head_branch: str):
    """
    GitHub's REST API has no direct "rebase branch A onto branch B"
    endpoint outside of a pull request -- a true rebase-merge only exists
    as a PR merge strategy. So a rebase here means: open a PR from
    head_branch into base_branch, then merge it with merge_method=rebase.
    If a PR already exists between these branches, reuse it instead of
    erroring.
    """
    token = installation_access_token(installation_id)
    pr = _github_request(
        "POST",
        f"https://api.github.com/repos/{repo_full_name}/pulls",
        token=token,
        json={
            "title": f"Rebase {head_branch} onto {base_branch}",
            "head": head_branch,
            "base": base_branch,
        },
    )
    if "number" not in pr:
        # 422 "A pull request already exists" -- look it up instead of failing.
        existing = _github_request(
            "GET",
            f"https://api.github.com/repos/{repo_full_name}/pulls",
            token=token,
            params={"head": f"{repo_full_name.split('/')[0]}:{head_branch}", "base": base_branch, "state": "open"},
        )
        if not existing:
            raise GitHubIntegrationError(f"Could not open or find a pull request to rebase: {pr}")
        pr = existing[0]

    return _github_request(
        "PUT",
        f"https://api.github.com/repos/{repo_full_name}/pulls/{pr['number']}/merge",
        token=token,
        json={"merge_method": "rebase"},
    )


def ensure_dockerfile(
    *, installation_id: str, repo_full_name: str, branch: str, path: str, dockerfile_content: str, extra_files: dict[str, str] | None = None
) -> str | None:
    """
    docs/dev/06-odoo-pipeline.md: the customer's Git repository contains
    only their custom addons (and a runcify.yaml) -- never a Dockerfile,
    since it never needs to know how the image is actually built. Called
    before every Odoo deploy (environments/odoo_tasks.py); a no-op once
    the Dockerfile exists, so an advanced customer who commits their own
    (e.g. to add extra system packages) is never overwritten -- this only
    ever fills the files in the first time.

    Deliberately generic about *what* gets committed -- the caller
    (odoo_tasks.py) owns the actual Odoo-specific Dockerfile content and
    any files it needs alongside it (e.g. the real entrypoint script),
    passed in via extra_files. This used to hardcode a trivial
    "FROM <prebuilt base image>" Dockerfile pointing at a custom image
    (runcify/odoo-base:X.0) that had to be built and pushed to a real
    container registry by hand before it existed anywhere Coolify could
    pull it from -- a real one-time infra dependency for every new Odoo
    version. Committing a fully self-contained Dockerfile straight into
    the customer's own repo instead means Coolify builds directly from
    the real, public, always-available official `odoo:X.0` image with no
    registry, no push step, and no per-version setup ever required again.

    Returns the new commit sha if a commit was actually made, else None --
    the caller must deploy that sha instead of whatever sha triggered this
    deployment, since that sha is now ahead of it and lacks the file(s)
    this same deploy needs to build from.
    """
    import base64

    token = installation_access_token(installation_id)
    normalized = path.strip("/") or "."

    def _repo_path(name: str) -> str:
        return f"{normalized}/{name}" if normalized != "." else name

    dockerfile_path = _repo_path("Dockerfile")
    try:
        _github_request(
            "GET",
            f"https://api.github.com/repos/{repo_full_name}/contents/{dockerfile_path}",
            token=token,
            params={"ref": branch},
        )
        return None  # already exists -- leave it alone
    except GitHubIntegrationError as exc:
        if "404" not in str(exc):
            raise

    # Extra files (e.g. the entrypoint script the Dockerfile COPYs in)
    # committed first, so the Dockerfile's own commit -- the one that
    # actually gets deployed -- always has everything it needs already
    # present in the same tree.
    for name, file_content in (extra_files or {}).items():
        _github_request(
            "PUT",
            f"https://api.github.com/repos/{repo_full_name}/contents/{_repo_path(name)}",
            token=token,
            json={
                "message": f"Runcify: add {name} for Odoo deployment",
                "content": base64.b64encode(file_content.encode()).decode(),
                "branch": branch,
            },
        )

    result = _github_request(
        "PUT",
        f"https://api.github.com/repos/{repo_full_name}/contents/{dockerfile_path}",
        token=token,
        json={
            "message": "Runcify: add Dockerfile for Odoo deployment",
            "content": base64.b64encode(dockerfile_content.encode()).decode(),
            "branch": branch,
        },
    )
    return result["commit"]["sha"]


def add_deploy_key(*, installation_id: str, repo_full_name: str, public_key: str, title: str):
    """
    docs/install/04-deployment-engine-setup.md: registers Coolify's
    read-only SSH deploy key on a customer's private repo so
    deployment_engine/coolify_engine.py can git-clone it. Idempotent --
    GitHub 422s "key is already in use" if this exact key is already
    attached, which is not an error for our purposes.
    """
    token = installation_access_token(installation_id)
    try:
        return _github_request(
            "POST",
            f"https://api.github.com/repos/{repo_full_name}/keys",
            token=token,
            json={"title": title, "key": public_key, "read_only": True},
        )
    except GitHubIntegrationError as exc:
        if "already in use" not in str(exc):
            raise
        return None


def branch_head(*, installation_id: str, repo_full_name: str, branch: str):
    token = installation_access_token(installation_id)
    ref = _github_request(
        "GET",
        f"https://api.github.com/repos/{repo_full_name}/git/ref/heads/{branch}",
        token=token,
    )
    sha = ref["object"]["sha"]
    commit = _github_request(
        "GET",
        f"https://api.github.com/repos/{repo_full_name}/commits/{sha}",
        token=token,
    )
    return {
        "sha": sha,
        "message": commit.get("commit", {}).get("message", "").splitlines()[0],
        "author": commit.get("commit", {}).get("author", {}).get("name", ""),
        "url": commit.get("html_url", ""),
    }


# -- repository collaborators (needs the GitHub App's "Administration: read and write" repository permission) ----------

_USERNAME = __import__("re").compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def valid_username(value: str) -> bool:
    return bool(_USERNAME.match(value or "")) and "--" not in value


def add_collaborator(*, installation_id: str, repo_full_name: str, username: str, permission: str = "pull") -> str:
    """Invite a GitHub user to the repository. Returns 'invited' (GitHub emails them an invitation to accept) or 'added' (already had access)."""
    if not valid_username(username):
        raise GitHubIntegrationError("That is not a valid GitHub username.")
    token = installation_access_token(installation_id)
    res = requests.put(
        f"https://api.github.com/repos/{repo_full_name}/collaborators/{username}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        json={"permission": permission if permission in ("pull", "push") else "pull"},
        timeout=20,
    )
    if res.status_code == 201:
        return "invited"
    if res.status_code == 204:
        return "added"
    if res.status_code in (403, 404):
        raise GitHubIntegrationError(
            f"GitHub would not add {username}: the user or repository was not found, or the GitHub App lacks the 'Administration: read and write' permission."
        )
    raise GitHubIntegrationError(f"GitHub could not add the collaborator ({res.status_code}).")


def remove_collaborator(*, installation_id: str, repo_full_name: str, username: str) -> str:
    """Take a user off the repository, and cancel an invitation they have not accepted. Returns 'removed' or 'not_found'."""
    if not valid_username(username):
        raise GitHubIntegrationError("That is not a valid GitHub username.")
    token = installation_access_token(installation_id)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    res = requests.delete(f"https://api.github.com/repos/{repo_full_name}/collaborators/{username}", headers=headers, timeout=20)
    if res.status_code == 204:
        return "removed"
    if res.status_code in (403,):
        raise GitHubIntegrationError("GitHub refused: the GitHub App lacks the 'Administration: read and write' permission.")
    inv = requests.get(f"https://api.github.com/repos/{repo_full_name}/invitations?per_page=100", headers=headers, timeout=20)
    if inv.status_code == 200:
        for row in inv.json():
            if (row.get("invitee") or {}).get("login", "").lower() == username.lower():
                requests.delete(f"https://api.github.com/repos/{repo_full_name}/invitations/{row['id']}", headers=headers, timeout=20)
                return "removed"
    return "not_found"


def list_collaborators(*, installation_id: str, repo_full_name: str) -> list[dict]:
    """People with access to the repository (direct collaborators) plus pending invitations. Needs the App's Administration permission."""
    token = installation_access_token(installation_id)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    out = []
    res = requests.get(f"https://api.github.com/repos/{repo_full_name}/collaborators?affiliation=direct&per_page=100", headers=headers, timeout=20)
    if res.status_code in (403, 404):
        raise GitHubIntegrationError("GitHub refused: the GitHub App needs the 'Administration: read' permission on this repository to list its collaborators.")
    if res.status_code != 200:
        raise GitHubIntegrationError(f"GitHub could not list the collaborators ({res.status_code}).")
    for c in res.json():
        perms = c.get("permissions") or {}
        out.append({"username": c["login"], "permission": "push" if (perms.get("push") or perms.get("admin")) else "pull", "state": "added", "avatar": c.get("avatar_url", "")})
    inv = requests.get(f"https://api.github.com/repos/{repo_full_name}/invitations?per_page=100", headers=headers, timeout=20)
    if inv.status_code == 200:
        for i in inv.json():
            who = i.get("invitee") or {}
            out.append({"username": who.get("login", ""), "permission": "push" if i.get("permissions") in ("write", "admin") else "pull", "state": "invited", "avatar": who.get("avatar_url", "")})
    return out


def search_users(*, installation_id: str, query: str) -> list[dict]:
    """A few GitHub accounts matching what was typed, to choose from."""
    token = installation_access_token(installation_id)
    res = requests.get("https://api.github.com/search/users", params={"q": query, "per_page": 6}, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, timeout=15)
    if res.status_code != 200:
        return []
    return [{"login": u["login"], "avatar": u.get("avatar_url", "")} for u in res.json().get("items", [])]


def list_branches(*, installation_id: str, repo_full_name: str, limit: int = 300) -> list[str]:
    """Branch names of the repository, default first is not guaranteed. Reads GitHub only; nothing is built."""
    token = installation_access_token(installation_id)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    names: list[str] = []
    page = 1
    while len(names) < limit:
        res = requests.get(f"https://api.github.com/repos/{repo_full_name}/branches?per_page=100&page={page}", headers=headers, timeout=20)
        if res.status_code != 200:
            raise GitHubIntegrationError(f"GitHub could not list the branches ({res.status_code}).")
        batch = [b["name"] for b in res.json()]
        names += batch
        if len(batch) < 100:
            break
        page += 1
    return names[:limit]

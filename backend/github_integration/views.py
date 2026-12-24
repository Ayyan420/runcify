"""Connecting GitHub, choosing and creating repositories. Who may use what: github_integration/access.py."""

import re

from django.conf import settings
from urllib.parse import urlencode
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from github_integration import access
from github_integration.client import (
    GitHubIntegrationError,
    create_repo_from_template,
    exchange_oauth_code,
    list_owners,
    valid_username,
)
from branding.models import StackConfig


SAFE_REPO = re.compile(r"^(?!.*\.\.)[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}\Z")


class GitHubInstallUrlView(APIView):
    """GET /github/install-url/"""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if not settings.GITHUB_APP_ID:
            return Response(
                {"error": {"code": "github_not_configured", "message": "GITHUB_APP_ID is not set."}},
                status=503,
            )
        # The app's public "slug" (not GITHUB_APP_ID) is what goes in this
        # URL -- set once the App is registered, see
        # docs/install/07-secrets-and-integrations.md.
        app_slug = settings.GITHUB_APP_SLUG or "runcify"
        return Response({"install_url": f"https://github.com/apps/{app_slug}/installations/new"})


class GitHubInstallationsView(APIView):
    """GET /github/installations/ -- the installations GitHub confirmed for this person, newest first, so that a second project needs no new connection."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        rows = [{"id": link.installation_id, "account": link.account} for link in access.links_of(request.user).order_by("-verified_at")]
        return Response({"installation_ids": [r["id"] for r in rows], "installations": rows})


class GitHubReposView(APIView):
    """GET /github/repos/?installation_id= -- the repositories of it that this person may open."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        installation_id = request.query_params.get("installation_id")
        if not installation_id:
            return Response({"error": {"code": "missing_installation_id", "message": "installation_id is required."}}, status=400)
        try:
            repos = access.visible_repos(request.user, installation_id)
        except GitHubIntegrationError as exc:
            return Response({"error": {"code": "github_api_error", "message": str(exc)}}, status=503)
        if repos is None:
            return Response({"error": {"code": "installation_not_owned", "message": "This GitHub installation is not connected to your account."}}, status=403)
        return Response({"installation_id": installation_id, "repos": repos})


class GitHubTemplatesView(APIView):
    """
    GET /github/templates/ -- starter-template repos per
    docs/user/02-connecting-github.md's "Starting from scratch" flow.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        # Reads StackConfig.template_repo (Django Admin -> Branding ->
        # Stack catalog -> "Starter template") instead of a hardcoded list.
        # This used to hardcode "your-org/..." placeholders that were never
        # real repos, so "start from a template" 404ed for every stack,
        # every time (github_integration.client.create_repo_from_template
        # calls GitHub's /generate endpoint, which 404s against a repo
        # that isn't real and marked as a template) -- confirmed by
        # actually clicking through the flow. A later fix swapped in one
        # real repo but left it hardcoded in Python, which is the wrong
        # home for operator-configurable data in this codebase (every
        # other per-stack setting -- versions, database availability -- is
        # StackConfig, admin-editable, not a code constant). Stacks with a
        # blank template_repo are simply absent here; the frontend hides
        # "start from a template" for any stack this endpoint doesn't list.
        templates = (
            StackConfig.objects.filter(is_active=True)
            .exclude(template_repo="")
            .values_list("stack", "template_repo")
        )
        return Response({"templates": [{"stack": stack, "template_repo": repo} for stack, repo in templates]})


class GitHubOAuthUrlView(APIView):
    """
    GET /github/oauth-url/ -- the person signs in at GitHub and comes back with a code for GitHubOwnersView. Needed to know which installations and
    repositories are theirs, and to create a repository in their name.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if not settings.GITHUB_APP_CLIENT_ID:
            return Response(
                {"error": {"code": "github_not_configured", "message": "GITHUB_APP_CLIENT_ID is not set."}},
                status=503,
            )
        params = urlencode({
            "client_id": settings.GITHUB_APP_CLIENT_ID,
            "state": access.new_state(request.user),
            "redirect_uri": f"{settings.FRONTEND_URL}/projects/new",
        })
        url = f"https://github.com/login/oauth/authorize?{params}"
        return Response({"oauth_url": url})


class GitHubCreateRepoView(APIView):
    """POST /github/create-repo/"""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        code = request.data.get("code")
        access_token = request.data.get("access_token")
        template_repo = request.data.get("template_repo")
        repo_name = request.data.get("repo_name")
        private = bool(request.data.get("private", True))
        owner = str(request.data.get("owner") or "").strip()
        if owner and not valid_username(owner):
            return Response({"error": {"code": "invalid_owner", "message": "That is not a GitHub account or organization name."}}, status=400)
        if not template_repo or not repo_name:
            return Response({"error": {"code": "invalid_request", "message": "template_repo and repo_name are required."}}, status=400)
        try:
            handle = str(request.data.get("handle") or "")
            token = access_token or (_token_of(request.user, handle) if handle else exchange_oauth_code(code))
            repo = create_repo_from_template(token=token, template_repo=template_repo, repo_name=repo_name, private=private, new_owner=owner)
        except GitHubIntegrationError as exc:
            return Response({"error": {"code": "github_api_error", "message": str(exc)}}, status=503)
        try:
            installation_id = access.created_repo(request.user, repo["full_name"])
        except GitHubIntegrationError:  # the repository exists by now: it can be chosen from the list
            installation_id = ""
        return Response(
            {
                "full_name": repo["full_name"],
                "default_branch": repo.get("default_branch") or "main",
                "html_url": repo.get("html_url"),
                "installation_id": installation_id,  # "" = the App is not installed on that account yet
            },
            status=status.HTTP_201_CREATED,
        )


class GitHubOwnersView(APIView):
    """POST /github/owners/ {code, state} -- connects this person's GitHub: which installations they may use, and where a new repository can go. The code works once, so the token it gives is kept for ten minutes, encrypted, under a handle
    that only this user can use to create the repository."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        import secrets

        from django.core.cache import cache
        from encrypted_model_fields.fields import encrypt_str

        if not access.take_state(request.user, str(request.data.get("state") or "")):
            return Response({"error": {"code": "bad_state", "message": "This GitHub link expired or was not started by you. Press Connect GitHub again."}}, status=400)
        try:
            token = exchange_oauth_code(str(request.data.get("code") or ""))
            links = access.connect(request.user, token)
            owners = list_owners(token)
        except GitHubIntegrationError as exc:
            return Response({"error": {"code": "github_api_error", "message": str(exc)}}, status=503)
        handle = secrets.token_urlsafe(24)
        cache.set(f"github-token:{request.user.pk}:{handle}", encrypt_str(token).decode(), 600)
        return Response({"owners": owners, "handle": handle, "installations": [{"id": link.installation_id, "account": link.account} for link in links]})


def _token_of(user, handle: str) -> str:
    from django.core.cache import cache
    from encrypted_model_fields.fields import decrypt_str

    stored = cache.get(f"github-token:{user.pk}:{handle}")
    if not stored:
        raise GitHubIntegrationError("This took longer than ten minutes. Connect to GitHub again.")
    return decrypt_str(stored)


class GitHubDetectStackView(APIView):
    """
    POST /github/detect-stack/ -- auto-detects stack and version (Odoo 17/18/19/20,
    Django, Node, FastAPI, Flask, Dockerfile) from repository name, branch,
    and repository structure.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        repo_full_name = (request.data.get("repo_full_name") or "").strip()
        branch = (request.data.get("branch") or request.data.get("default_branch") or "").strip()
        installation_id = (request.data.get("installation_id") or "").strip()

        file_list = []
        manifest_content = None
        requirements_content = None
        package_json_content = None

        if installation_id.isdigit() and SAFE_REPO.match(repo_full_name) and access.may_use(request.user, installation_id, repo_full_name):
            try:
                from github_integration.client import _github_request, installation_access_token

                token = installation_access_token(installation_id)
                ref_param = {"ref": branch} if branch else {}
                contents = _github_request(
                    "GET",
                    f"https://api.github.com/repos/{repo_full_name}/contents",
                    token=token,
                    params=ref_param,
                )
                if isinstance(contents, list):
                    file_list = [item.get("name", "") for item in contents if isinstance(item, dict)]
                    manifest_item = next(
                        (i for i in contents if i.get("name") in ["__manifest__.py", "__openerp__.py", "odoo.conf"]),
                        None,
                    )
                    if manifest_item and manifest_item.get("download_url"):
                        import requests

                        resp = requests.get(manifest_item["download_url"], timeout=5)
                        if resp.status_code == 200:
                            manifest_content = resp.text

                    req_item = next(
                        (i for i in contents if i.get("name") in ["requirements.txt", "Pipfile", "pyproject.toml"]),
                        None,
                    )
                    if req_item and req_item.get("download_url"):
                        import requests

                        resp = requests.get(req_item["download_url"], timeout=5)
                        if resp.status_code == 200:
                            requirements_content = resp.text

                    pkg_item = next((i for i in contents if i.get("name") == "package.json"), None)
                    if pkg_item and pkg_item.get("download_url"):
                        import requests

                        resp = requests.get(pkg_item["download_url"], timeout=5)
                        if resp.status_code == 200:
                            package_json_content = resp.text
            except Exception:
                pass

        from environments.odoo_config import detect_stack_from_repo

        result = detect_stack_from_repo(
            repo_name=repo_full_name,
            branch=branch,
            file_list=file_list,
            manifest_content=manifest_content,
            requirements_content=requirements_content,
            package_json_content=package_json_content,
        )
        return Response(result)


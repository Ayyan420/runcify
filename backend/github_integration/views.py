"""
docs/dev/04-api-reference.md GitHub connection + branding endpoints, and
docs/install/07-secrets-and-integrations.md for the App configuration these
depend on. Everything here is a scaffold: real calls to GitHub's REST API
(via a library such as PyGithub or a thin requests wrapper using the App's
JWT + installation token) are TODOs, marked explicitly rather than faked
silently, so nobody mistakes this for working GitHub integration.
"""

from django.conf import settings
from django.urls import reverse
from urllib.parse import urlencode
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from github_integration.client import (
    GitHubIntegrationError,
    create_repo_from_template,
    exchange_oauth_code,
    list_installation_repos,
    list_owners,
    valid_username,
)
from branding.models import StackConfig
from github_integration.models import GitHubInstallationLink
from projects.models import Project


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


class GitHubCallbackView(APIView):
    """GET /github/callback/ -- GitHub redirects here post-install."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        installation_id = request.query_params.get("installation_id")
        if not installation_id:
            return Response({"error": {"code": "missing_installation_id", "message": ""}}, status=400)
        # This is the one trusted moment we have: GitHub only redirects here
        # after *this* logged-in user completed the install flow in their
        # own browser session, so this is where we bind installation_id to
        # request.user for GitHubReposView's ownership check below.
        GitHubInstallationLink.objects.get_or_create(user=request.user, installation_id=installation_id)
        return Response({"installation_id": installation_id, "redirect_url": f"{settings.FRONTEND_URL}/dashboard?github_installation_id={installation_id}"})


class GitHubInstallationsView(APIView):
    """
    GET /github/installations/ -- this user's already-linked GitHub App
    installations (GitHubCallbackView records one every time the install
    flow completes). Without this, CreateProjectPage had no way to know a
    returning user already connected GitHub on an earlier project and
    forced them through the full github.com install round-trip again for
    every single new project, even when they wanted to reuse the same
    repos/installation. The frontend calls this on mount and skips
    straight to the repo picker when a link already exists.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        installation_ids = list(
            GitHubInstallationLink.objects.filter(user=request.user)
            .order_by("-created_at")
            .values_list("installation_id", flat=True)
            .distinct()
        )
        return Response({"installation_ids": installation_ids})


class GitHubReposView(APIView):
    """GET /github/repos/ -- repos this installation is authorized for."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        installation_id = request.query_params.get("installation_id")
        if not installation_id:
            return Response({"error": {"code": "missing_installation_id", "message": "installation_id is required."}}, status=400)
        owns_installation = (
            request.user.is_superuser
            or GitHubInstallationLink.objects.filter(user=request.user, installation_id=installation_id).exists()
            or Project.objects.for_user(request.user).filter(github_installation__installation_id=installation_id).exists()
        )
        if not owns_installation:
            return Response(
                {"error": {"code": "installation_not_owned", "message": "This GitHub installation is not connected to your account."}},
                status=403,
            )
        try:
            repos = list_installation_repos(installation_id)
        except GitHubIntegrationError as exc:
            return Response({"error": {"code": "github_api_error", "message": str(exc)}}, status=503)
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
    GET /github/oauth-url/ -- user-to-server OAuth authorization, only
    needed for the "create a new repository" path (an installation token
    alone cannot create a personal-account repo). See
    docs/dev/03-data-model.md's GitHubInstallation note.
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
            "scope": "repo",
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
        return Response(
            {
                "full_name": repo["full_name"],
                "default_branch": repo.get("default_branch") or "main",
                "html_url": repo.get("html_url"),
            },
            status=status.HTTP_201_CREATED,
        )


class GitHubOwnersView(APIView):
    """POST /github/owners/ {code} -- where a new repository can go. The code works once, so the token it gives is kept for ten minutes, encrypted, under a handle
    that only this user can use to create the repository."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        import secrets

        from django.core.cache import cache
        from encrypted_model_fields.fields import encrypt_str

        try:
            token = exchange_oauth_code(str(request.data.get("code") or ""))
            owners = list_owners(token)
        except GitHubIntegrationError as exc:
            return Response({"error": {"code": "github_api_error", "message": str(exc)}}, status=503)
        handle = secrets.token_urlsafe(24)
        cache.set(f"github-token:{request.user.pk}:{handle}", encrypt_str(token).decode(), 600)
        return Response({"owners": owners, "handle": handle})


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

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        repo_full_name = (request.data.get("repo_full_name") or "").strip()
        branch = (request.data.get("branch") or request.data.get("default_branch") or "").strip()
        installation_id = (request.data.get("installation_id") or "").strip()

        file_list = []
        manifest_content = None
        requirements_content = None
        package_json_content = None

        if installation_id and repo_full_name and not installation_id.startswith("manual-"):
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


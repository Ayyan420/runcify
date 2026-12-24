"""
docs/dev/04-api-reference.md: POST /webhooks/github/ -- verified via
signature, idempotent per GitHub delivery ID. docs/dev/05-deployment-
engine-adapter.md's full sequence (subscription check, lock, deploy) lives
in environments/tasks.py; this view is just the entry point.
"""

import hashlib
import hmac

from django.conf import settings
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from branding.models import BrandConfig, PlatformConfig
from deployment_engine.adapter import get_engine
from deployment_engine.placement import NoCapacityAvailable, select_server_for_environment
from environments.models import Domain
from environments.models import Environment
from environments.tasks import trigger_deployment
from environments.views import LOCKED_SUBSCRIPTION_STATUSES, _project_region
from projects.models import GitHubInstallation


def _recompute_extra_staging(project):
    subscription = getattr(project, "subscription", None)
    if not subscription:
        return
    staging_count = Environment.objects.filter(project=project, kind="staging").count()
    extra = max(0, staging_count - subscription.plan.included_staging_count)
    if subscription.extra_staging_count != extra:
        subscription.extra_staging_count = extra
        subscription.save(update_fields=["extra_staging_count"])


def _find_installations(payload):
    """
    Real bug found by a live signature-valid webhook test this session:
    every call site here used to do a bare
    GitHubInstallation.objects.filter(repo_full_name=...).first(), with no
    way to tell two Runcify projects apart if they'd ever pointed at the
    same repo_full_name (this test data alone had 15+ projects sharing one
    real test repo) -- and no exclusion of soft-deleted projects at all,
    so a live push actually matched a *deleted* project's installation
    row first and got silently ignored instead of reaching the real,
    live project. A real GitHub App webhook payload always carries the
    installation that actually delivered it (payload["installation"]["id"]),
    which is the authoritative disambiguator -- repo_full_name alone
    never was.
    """
    repo_full_name = payload.get("repository", {}).get("full_name")
    installation_id = str((payload.get("installation") or {}).get("id") or "").strip()

    qs = GitHubInstallation.objects.filter(repo_full_name=repo_full_name, project__deleted_at__isnull=True)
    if installation_id:
        qs = qs.filter(installation_id=installation_id)
    return list(qs.select_related("project__workspace", "project__subscription__plan").order_by("project__created_at"))  # a cloned project shares its repository


def _verify_signature(request) -> bool:
    if not settings.GITHUB_APP_WEBHOOK_SECRET:
        return settings.DEBUG  # allow through only in local dev with no secret configured
    signature = request.headers.get("X-Hub-Signature-256", "")
    digest = "sha256=" + hmac.new(
        settings.GITHUB_APP_WEBHOOK_SECRET.encode(), request.body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature, digest)


class GitHubWebhookView(APIView):
    permission_classes = [permissions.AllowAny]  # verified by signature, not by auth token

    def post(self, request):
        if not _verify_signature(request):
            return Response({"error": {"code": "invalid_signature", "message": ""}}, status=403)

        event = request.headers.get("X-GitHub-Event")
        delivery_id = request.headers.get("X-GitHub-Delivery", "")

        if event == "create":
            return self._handle_create(request.data)
        if event == "delete":
            return self._handle_delete(request.data)
        if event != "push":
            return Response({"ignored": event}, status=status.HTTP_200_OK)

        payload = request.data
        ref = payload.get("ref", "")  # "refs/heads/<branch>"
        if not ref.startswith("refs/heads/"):
            return Response({"ignored": "not a branch"}, status=200)  # a tag may be called "main" too
        branch = ref.removeprefix("refs/heads/")  # a branch name can hold slashes: feature/login
        commit_sha = payload.get("after")
        if commit_sha == "0" * 40 or payload.get("deleted"):
            return self._delete_branch_environment(payload, branch)

        return self._each(payload, lambda found: self._push(found, payload, branch, commit_sha, delivery_id))

    def _each(self, payload, handle):
        """Runs `handle` for every project of the repository. The answer is the first that did something, else the first."""
        answers = [handle(found) for found in _find_installations(payload)]
        if not answers:
            return Response({"ignored": "no matching installation"}, status=200)
        return next((a for a in answers if "ignored" not in a.data), answers[0])

    def _push(self, installation, payload, branch, commit_sha, delivery_id):
        installation.last_webhook_at = timezone.now()
        installation.save(update_fields=["last_webhook_at"])

        environment = Environment.objects.filter(project=installation.project, branch=branch).first()
        if not environment:
            return Response({"ignored": "no environment mapped to this branch"}, status=200)

        subscription = getattr(installation.project, "subscription", None)
        if not subscription or subscription.status not in ("trialing", "active"):
            return Response({"ignored": "subscription not active"}, status=200)

        head_commit = payload.get("head_commit") or {}
        author = head_commit.get("author") or {}
        trigger_deployment(
            environment,
            commit_sha=commit_sha,
            triggered_by="push",
            github_delivery_id=delivery_id,
            commit_message=((head_commit.get("message") or "").splitlines() or [""])[0],
            commit_author=author.get("name") or author.get("username") or "",
            commit_url=head_commit.get("url") or "",
        )
        return Response({"queued": True}, status=status.HTTP_202_ACCEPTED)

    def _handle_create(self, payload):
        if payload.get("ref_type") != "branch":
            return Response({"ignored": "non-branch create"}, status=200)
        branch = payload.get("ref")
        return self._each(payload, lambda found: self._create(found, branch))

    def _create(self, installation, branch):
        project = installation.project
        if Environment.objects.filter(project=project, branch=branch).exists():
            return Response({"ignored": "branch already mapped"}, status=200)
        subscription = getattr(project, "subscription", None)
        if not subscription:
            return Response({"ignored": "no subscription"}, status=200)
        if subscription.status in LOCKED_SUBSCRIPTION_STATUSES:
            return Response({"ignored": "subscription locked"}, status=200)
        try:
            server = select_server_for_environment(project.workspace, subscription.plan, "staging", _project_region(project), project=project)
        except NoCapacityAvailable as exc:
            record("environment.github_branch_sync_failed", project, branch=branch, error=str(exc))
            return Response({"ignored": "no capacity"}, status=200)

        env = Environment.objects.create(project=project, kind="development", branch=branch, server=server)
        platform = PlatformConfig.objects.first()
        development_database_mode = getattr(platform, "development_database_mode", "separate_empty")
        if development_database_mode == "none":
            env.db_ref = "none"
            env.save(update_fields=["db_ref"])
        brand = BrandConfig.objects.first()
        from branding.domains import default_environment_domain

        brand_domain = default_environment_domain()
        slug = f"{project.name.lower().replace(' ', '-')}-{str(project.id)[:8]}-{branch.lower().replace('/', '-')}"
        Domain.objects.create(environment=env, hostname=f"{slug}.{brand_domain}")
        record(
            "environment.created_from_github",
            env,
            kind="development",
            branch=branch,
            development_database_mode=development_database_mode,
        )
        return Response({"created": True, "environment_id": str(env.id)}, status=status.HTTP_201_CREATED)

    def _handle_delete(self, payload):
        if payload.get("ref_type") != "branch":
            return Response({"ignored": "non-branch delete"}, status=200)
        return self._delete_branch_environment(payload, payload.get("ref"))

    def _delete_branch_environment(self, payload, branch):
        return self._each(payload, lambda found: self._delete(found, branch))

    def _delete(self, installation, branch):
        env = Environment.objects.filter(project=installation.project, branch=branch).first()
        if not env:
            return Response({"ignored": "no environment mapped to this branch"}, status=200)
        if env.kind == "production":
            record("environment.github_branch_delete_ignored", env, branch=branch, reason="production")
            return Response({"ignored": "production branch delete"}, status=200)
        kind = env.kind
        env_id = str(env.id)
        try:
            get_engine().delete(env)
        except Exception as exc:
            record("environment.github_branch_engine_delete_failed", env, branch=branch, error=str(exc))
        env.delete()
        if kind == "staging":
            _recompute_extra_staging(installation.project)
        record("environment.deleted_from_github", installation.project, branch=branch, kind=kind, environment_id=env_id)
        return Response({"deleted": True, "environment_id": env_id})

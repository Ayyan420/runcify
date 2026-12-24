import re
from datetime import datetime, timedelta, timezone
from io import BytesIO

from django.conf import settings
from projects.roles import ADMIN_ROLES, PRODUCTION_DATA_ROLES
from django.db.models import Q
from django.http import FileResponse
from django.utils.text import slugify
from django.shortcuts import get_object_or_404
from core.pagination import LargeListPagination
from rest_framework import generics, permissions, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEvent, record
from branding.email_delivery import send_platform_email
from branding.models import BrandConfig, PlatformConfig
from core.otp import generate_otp, verify_otp
from deployment_engine.adapter import get_engine
from deployment_engine.locks import EnvironmentLocked
from deployment_engine.placement import NoCapacityAvailable, select_server_for_environment
from environments import long_ops
from environments.backup_storage import BackupStorageError, checksum, get_backup_storage, read_backup
from environments.db_inspection import (
    delete_temp_import,
    get_temp_import,
    inspect_database_file,
    prepare_restore_payload,
    save_temp_import,
)
from environments.models import BackupRecord, Domain, Environment
from environments.models import Secret
from environments.serializers import (
    BackupImportExecuteSerializer,
    BackupImportOTPRequestSerializer,
    BackupRecordSerializer,
    CustomDomainCreateSerializer,
    CustomSSLUploadSerializer,
    DeploymentSerializer,
    DevelopmentEnvironmentCreateSerializer,
    DomainSerializer,
    EnvironmentMetricsSerializer,
    EnvironmentSerializer,
    MetricPointSerializer,
    RestoreOTPConfirmSerializer,
    RestoreOTPRequestSerializer,
    SlowRouteSerializer,
    SecretSerializer,
    StagingEnvironmentCreateSerializer,
)
from environments.shell_tickets import issue_ticket
from environments.tasks import trigger_deployment
from github_integration.client import (
    COMMITS_PER_PAGE,
    get_commit,
    list_commits,
    GitHubIntegrationError,
    branch_head,
    create_branch_from_source,
    delete_branch,
    merge_branch,
    rebase_branch,
)
from projects.models import Project

# docs/user/05-logs-and-monitoring.md: the date-range choices exposed on
# both the Logs and Monitor tabs.
RANGE_HOURS = {"1h": 1, "24h": 24, "2d": 48, "7d": 168, "14d": 336, "30d": 720}


def _project_role(user, project):
    if user.is_superuser or project.workspace.owner_id == user.id:
        return "owner"
    member = project.members.filter(user=user).first()
    return member.role if member else None


def _deny(message="You do not have permission for this project action."):
    return Response({"error": {"code": "forbidden", "message": message}}, status=403)


def _unavailable(code, exc):
    return Response({"error": {"code": code, "message": str(exc)}}, status=503)


def _locked_response():
    return Response({"error": {"code": "environment_locked", "message": "This environment has a deployment or restore already in progress."}}, status=409)


def _started(still_working: bool) -> dict:
    return {"started": True, "message": long_ops.StillWorking.message} if still_working else {}


def _project_region(project):
    """
    Project has no region field of its own -- the region a customer picked
    at creation only exists as a side effect of which Server production
    landed on. Adding a staging/development environment later must stay
    in that same region rather than letting select_server_for_environment
    fall back to "anywhere with capacity", which could otherwise silently
    place it across the world from production (a real latency/data-
    residency surprise, not just a style issue).
    """
    production = project.environments.filter(kind="production").select_related("server").first()
    return production.server.region if production and production.server else project.region_code or None


LOCKED_SUBSCRIPTION_STATUSES = ("awaiting_payment", "suspended", "expired", "cancelled")


def _subscription_locked(project) -> bool:
    """
    billing/tasks.py's _escalate_past_due() (and _expire_overdue_trials())
    stop a project's containers once, at the moment it becomes suspended/
    expired -- but stopping a container once does not stop the customer
    from immediately redeploying it, or spinning up a brand new staging/
    development environment right afterward. "Suspended" must mean
    completely locked out of triggering new infrastructure work, not just
    "we turned it off once." past_due/grace deliberately stay unlocked --
    matching this state machine's own "grace period, not immediate
    lockout" design -- only the terminal non-paying states block.
    """
    sub = getattr(project, "subscription", None)
    return bool(sub and sub.status in LOCKED_SUBSCRIPTION_STATUSES)


_SUBSCRIPTION_LOCKED_MESSAGE = "This project is suspended until it is paid. Open Billing to pay; it starts by itself after that."


def _subscription_locked_response():
    return Response({"error": {"code": "subscription_locked", "message": _SUBSCRIPTION_LOCKED_MESSAGE}}, status=402)


def _storage_message(exc) -> str:
    """What a customer sees when the platform's backup storage is broken: plain words, with the real
    detail (which credential is missing, and where to add it) emailed to the operator instead."""
    import logging

    from django.core.cache import cache

    logging.getLogger(__name__).error("backup storage unavailable: %s", exc)
    if cache.add("alert:backup-storage", 1, 3600):  # one email an hour, not one per click
        try:
            from branding.alerts import alert_operator

            alert_operator("Backup storage is not working", f"A customer could not use backups.\n\n{exc}")
        except Exception:
            pass
    return "Backups are not available right now. The platform operator has been told. Please try again later or contact support."


def _raise_subscription_locked():
    """
    Same lock as _subscription_locked_response(), for the handful of
    endpoints built on DRF generic views (ListCreateAPIView/DestroyAPIView)
    whose perform_create/get_object hooks can't return a Response
    directly, only raise -- matching this file's existing convention of
    raising a DRF exception locally at each such call site (e.g.
    PermissionDenied above) rather than a Response.
    """
    from rest_framework.exceptions import PermissionDenied

    raise PermissionDenied({"error": {"code": "subscription_locked", "message": _SUBSCRIPTION_LOCKED_MESSAGE}})


def _recompute_extra_staging(project):
    """Keep Subscription.extra_staging_count in sync with the actual
    number of staging environments, the same way ProjectCreateSerializer
    computes it at creation time -- billing.tasks.nightly_reconciliation
    reads this field, it must always reflect real usage, not just what
    was chosen once at signup."""
    subscription = getattr(project, "subscription", None)
    if not subscription:
        return
    staging_count = Environment.objects.filter(project=project, kind="staging").count()
    extra = max(0, staging_count - subscription.plan.included_staging_count)
    if subscription.extra_staging_count != extra:
        subscription.extra_staging_count = extra
        subscription.save(update_fields=["extra_staging_count"])


def _delete_github_branch(project, branch):
    """Best-effort: delete the real GitHub branch backing an environment
    when one exists. Never blocks the caller's own deletion -- a customer's
    environment record must still get cleaned up locally even if, say, the
    branch was already removed manually on GitHub, or the App's
    credentials are momentarily bad. manual-* installations (the pre-real-
    GitHub-Connect placeholder repos) never had a real branch to delete."""
    gh = getattr(project, "github_installation", None)
    if not gh or gh.installation_id.startswith("manual-"):
        return "skipped"
    try:
        delete_branch(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, branch=branch)
        return "deleted"
    except GitHubIntegrationError:
        return "failed"


def _seed_environment_from_production(target, actor):
    """
    Snapshot production and rebuild `target` from it -- the shared "get
    production's latest data" logic behind refresh-from-production, a
    brand-new staging environment, and promoting a development environment
    to staging (docs/dev/06-odoo-pipeline.md / dev/20-staging-refresh.md).

    Returns (id of the production backup it used, still_working). The id is
    None when production has no successful deployment yet: `target` is then
    deployed empty. May raise BackupStorageError, EnvironmentLocked or
    RuntimeError; the caller decides how to surface that.
    """
    try:
        return long_ops.run("seed", target, actor), False
    except long_ops.StillWorking:
        return None, True


def _no_production(user, env) -> bool:
    """True when this person's custom role is kept away from production and env is production."""
    if env.kind != "production" or user.is_superuser or env.project.workspace.owner_id == user.id:
        return False
    return env.project.members.filter(user=user, custom_role__isnull=False, custom_role__production_access=False).exists()


def _staging_blocked(user, env) -> bool:
    """True when the Owner limits who may change staging and development, and this person was not chosen."""
    if env.kind == "production" or not env.project.restrict_staging or user.is_superuser or env.project.workspace.owner_id == user.id:
        return False
    return not env.project.staging_access.filter(user=user).exists()


def _can_operate(user, env):
    if _no_production(user, env) or _staging_blocked(user, env):
        return False
    role = _project_role(user, env.project)
    if role in ADMIN_ROLES:
        return True
    if role == "developer" and env.kind != "production":
        return True
    return False


def _can_shell(user, env):
    if _no_production(user, env):
        return False
    return _can_shell_by_role(user, env)


def _can_shell_by_role(user, env):
    """
    The one real authorization check shared by all three shell surfaces:
    EnvironmentShellTicketView (browser terminal), EnvironmentShellConnectView
    (the info/status display), and the actual SSH gateway (environments/
    sshd.py, a separate process that imports this function directly).
    Locking a suspended/expired/cancelled project's containers once at the
    moment of suspension (billing/tasks.py) does nothing to stop a shell
    session opened moments later -- baking the lock in here, rather than
    at each HTTP call site individually, is what makes the real SSH
    gateway honor it too, since that process has no HTTP request to check
    a Response against.
    """
    if _subscription_locked(env.project):
        return False
    return _can_operate(user, env)


def _sync_environment_secrets(env):
    secrets = {secret.key: secret.value for secret in env.secrets.all()}
    get_engine().set_secrets(env, secrets)


class ProjectEnvironmentListView(generics.ListAPIView):
    """docs/dev/04-api-reference.md: GET /projects/{id}/environments/"""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = EnvironmentSerializer
    pagination_class = LargeListPagination

    def get_queryset(self):
        # get_object_or_404, not a raw .get() -- a project outside this
        # user's workspace(s) must 404, not raise an unhandled
        # DoesNotExist that DRF turns into a 500. Caught this by testing
        # with a second real user account, not by inspection.
        project = get_object_or_404(
            Project.objects.alive().for_user(self.request.user), pk=self.kwargs["project_id"]
        )
        return project.environments.select_related("server").prefetch_related("domains")


class DeploymentPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class EnvironmentDeploymentListView(generics.ListAPIView):
    """GET /environments/{id}/deployments/?status=&q=&page= -- q looks in the commit id, message and author."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = DeploymentSerializer
    pagination_class = DeploymentPagination
    STATUSES = {"live": ["succeeded"], "failed": ["failed", "rolled_back"], "running": ["queued", "building", "testing", "deploying"]}

    def get_queryset(self):
        env = get_object_or_404(
            Environment.objects.for_user(self.request.user), pk=self.kwargs["environment_id"]
        )
        found = env.deployments.all()
        chosen = self.STATUSES.get(self.request.query_params.get("status", ""))
        if chosen:
            found = found.filter(status__in=chosen)
        text = self.request.query_params.get("q", "").strip()[:100]
        if text:
            found = found.filter(Q(git_commit_sha__istartswith=text) | Q(commit_message__icontains=text) | Q(commit_author__icontains=text))
        return found


def _real_installation(project):
    gh = getattr(project, "github_installation", None)
    return gh if gh and not gh.installation_id.startswith("manual-") else None


class EnvironmentCommitsView(APIView):
    """GET /environments/{id}/commits/?page= -- commits of this environment's branch, newest first, to choose one to deploy."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__github_installation"), pk=environment_id)
        gh = _real_installation(env.project)
        if not gh:
            return Response({"commits": [], "more": False, "live": ""})
        try:
            page = min(max(int(request.query_params.get("page", 1)), 1), 100)
        except ValueError:
            page = 1
        try:
            commits = list_commits(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, branch=env.branch, page=page)
        except GitHubIntegrationError as exc:
            return Response({"error": {"code": "github_api_error", "message": str(exc)}}, status=503)
        live = env.deployments.filter(status="succeeded").first()
        return Response({"commits": commits, "more": len(commits) == COMMITS_PER_PAGE, "live": live.git_commit_sha if live else ""})


class DeploymentReturnView(APIView):
    """POST /environments/{id}/deployments/{deployment_id}/return/ -- put this earlier version live again.

    The code goes back, the database does not: it keeps what was written since. Odoo takes a safety backup first, like before every deploy."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id, deployment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id)
        old = get_object_or_404(env.deployments, pk=deployment_id)
        if not _can_operate(request.user, env):
            return _deny("Only owners/admins can deploy production. Developers can deploy staging/development only.")
        if _subscription_locked(env.project):
            return _subscription_locked_response()
        if old.status != "succeeded":
            return Response({"error": {"code": "never_live", "message": "That version was never live, so there is nothing to go back to."}}, status=409)
        if env.deployments.filter(status="succeeded").first() == old:
            return Response({"error": {"code": "already_live", "message": "That version is live now."}}, status=409)
        deployment = trigger_deployment(
            env, commit_sha=old.git_commit_sha, triggered_by="version", commit_message=old.commit_message, commit_author=old.commit_author,
            commit_url=old.commit_url, reuse_image=old.image_ref,
        )
        record("deployment.returned", deployment, actor=request.user, to=str(old.id))
        return Response(DeploymentSerializer(deployment).data, status=status.HTTP_202_ACCEPTED)


class EnvironmentDeployView(APIView):
    """docs/dev/04-api-reference.md: POST /environments/{id}/deploy/ {commit?} -- the branch's newest commit, or the one asked for."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project__workspace", "project__github_installation"),
            pk=environment_id,
        )
        if not _can_operate(request.user, env):
            return _deny("Only owners/admins can deploy production. Developers can deploy staging/development only.")
        if _subscription_locked(env.project):
            return _subscription_locked_response()

        # A real (non-"manual-") GitHub installation must resolve to the
        # actual current branch HEAD -- a real deployment engine rejects a
        # bogus all-zero sha outright ("not our ref"), unlike FakeEngine,
        # which never checked it. Only surfaced by clicking Redeploy
        # against a real CoolifyEngine deploy; every previous real deploy
        # in testing came from a webhook push, which already carries a
        # real commit sha and never goes through this manual endpoint.
        commit_sha, commit_message, commit_author, commit_url = "0" * 40, "", "", ""
        wanted = str(request.data.get("commit", "")).strip().lower()
        if wanted and not re.fullmatch(r"[0-9a-f]{7,40}", wanted):
            return Response({"error": {"code": "bad_commit", "message": "A commit is 7 to 40 characters, 0-9 and a-f."}}, status=400)
        gh = _real_installation(env.project)
        if wanted and not gh:
            return Response({"error": {"code": "no_github", "message": "Connect this project to GitHub to choose a commit."}}, status=409)
        if gh:
            try:
                head = get_commit(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, sha=wanted) if wanted else branch_head(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, branch=env.branch)
            except GitHubIntegrationError as exc:
                return Response({"error": {"code": "github_api_error", "message": str(exc)}}, status=503)
            commit_sha = head["sha"]
            commit_message = head["message"]
            commit_author = head["author"]
            commit_url = head["url"]

        deployment = trigger_deployment(
            env,
            commit_sha=commit_sha,
            triggered_by="commit" if wanted else "manual",
            commit_message=commit_message,
            commit_author=commit_author,
            commit_url=commit_url,
        )
        record("deployment.triggered", deployment, actor=request.user)
        return Response(DeploymentSerializer(deployment).data, status=status.HTTP_202_ACCEPTED)


class EnvironmentLogsView(APIView):
    """
    docs/dev/04-api-reference.md: GET /environments/{id}/logs/ -- scoped,
    server-mediated per dev/09-monitoring-logging.md. `?range=` selects how
    far back to look (1h/24h/2d/7d, default 24h); `?level=` optionally
    filters to warning/error only.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user), pk=environment_id)
        hours = RANGE_HOURS.get(request.query_params.get("range", "24h"), 24)
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        level = request.query_params.get("level")

        try:
            lines = [
                {"timestamp": line.timestamp.isoformat(), "text": line.text, "level": line.level}
                for line in get_engine().stream_logs(env, since=since)
                if not level or line.level == level
            ]
        except Exception as exc:  # noqa: BLE001  (an engine or network problem must not be a 500 for the customer)
            import logging

            logging.getLogger("runcify.environments").warning("logs unavailable: %s", exc)
            return _unavailable("logs_unavailable", "Logs are not available right now. Try again in a moment.")
        lines.sort(key=lambda l: l["timestamp"], reverse=True)
        return Response({"lines": lines})


class EnvironmentMetricsView(APIView):
    """
    GET /environments/{id}/metrics/ -- docs/dev/09-monitoring-logging.md's
    Monitor tab. Scoped the same way logs are: the API is the only thing
    with engine/Prometheus credentials, the customer never queries it directly.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user), pk=environment_id)
        try:
            metrics = get_engine().get_metrics(env)
        except (NotImplementedError, RuntimeError) as exc:
            return _unavailable("metrics_unavailable", exc)
        return Response(
            EnvironmentMetricsSerializer(
                {
                    "cpu_percent": metrics.cpu_percent,
                    "ram_used_mb": metrics.ram_used_mb,
                    "ram_limit_mb": metrics.ram_limit_mb,
                    "disk_used_gb": metrics.disk_used_gb,
                    "disk_limit_gb": metrics.disk_limit_gb,
                    "requests_per_minute": metrics.requests_per_minute,
                    "avg_response_ms": metrics.avg_response_ms,
                    "error_rate_percent": metrics.error_rate_percent,
                    "uptime_seconds": metrics.uptime_seconds,
                    "log_error_count_24h": metrics.log_error_count_24h,
                    "log_warning_count_24h": metrics.log_warning_count_24h,
                }
            ).data
        )


class EnvironmentMetricsHistoryView(APIView):
    """GET /environments/{id}/metrics/history/?range=24h -- trend chart data for the Monitor tab."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user), pk=environment_id)
        hours = RANGE_HOURS.get(request.query_params.get("range", "24h"), 24)
        try:
            points = get_engine().get_metrics_history(env, hours)
        except (NotImplementedError, RuntimeError) as exc:
            return _unavailable("metrics_unavailable", exc)
        return Response(
            {
                "points": MetricPointSerializer(
                    [
                        {
                            "timestamp": p.timestamp,
                            "cpu_percent": p.cpu_percent,
                            "ram_used_mb": p.ram_used_mb,
                            "requests_per_minute": p.requests_per_minute,
                            "disk_read_kbps": p.disk_read_kbps,
                            "disk_write_kbps": p.disk_write_kbps,
                        }
                        for p in points
                    ],
                    many=True,
                ).data
            }
        )


class EnvironmentSlowRoutesView(APIView):
    """GET /environments/{id}/metrics/slow-routes/?range=24h -- Monitor tab's slowest-routes panel."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user), pk=environment_id)
        hours = RANGE_HOURS.get(request.query_params.get("range", "24h"), 24)
        try:
            routes = get_engine().get_slow_routes(env, hours)
        except (NotImplementedError, RuntimeError) as exc:
            return _unavailable("metrics_unavailable", exc)
        return Response(
            {
                "routes": SlowRouteSerializer(
                    [{"path": r.path, "avg_ms": r.avg_ms, "call_count": r.call_count} for r in routes],
                    many=True,
                ).data
            }
        )


class EnvironmentShellConnectView(APIView):
    """
    GET /environments/{id}/shell/connect/ -- docs/dev/19-restricted-shell.md.
    Real shell access is a real `ssh` connection (environments/sshd.py),
    not something this HTTP API executes -- this endpoint only tells the
    dashboard what command to show the customer and whether they're even
    allowed to run it, using the exact same role check the SSH gateway
    itself re-checks at connect time.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id)
        authorized = _can_shell(request.user, env)
        recent_sessions = [
            {
                "user_email": event.metadata.get("user_email", ""),
                "ip": event.metadata.get("ip", ""),
                "started_at": event.metadata.get("started_at"),
                "ended_at": event.metadata.get("ended_at"),
                "duration_seconds": event.metadata.get("duration_seconds"),
            }
            for event in AuditEvent.objects.filter(target_type="Environment", target_id=env.id, action="environment.shell_session")[:10]
        ]
        if not authorized and _subscription_locked(env.project):
            reason = _SUBSCRIPTION_LOCKED_MESSAGE
        elif not authorized:
            reason = "Shell access is limited to owners/admins, or developers on non-production environments."
        else:
            reason = None
        return Response(
            {
                "authorized": authorized,
                "reason": reason,
                "ssh_username": f"env-{env.id}",
                "gateway_host": settings.SSH_GATEWAY_HOST,
                "gateway_port": settings.SSH_GATEWAY_PORT,
                "has_ssh_key": request.user.ssh_keys.exists(),
                "recent_sessions": recent_sessions,
            }
        )


class EnvironmentShellTicketView(APIView):
    """
    POST /environments/{id}/shell/ticket/ -- issues a short-lived,
    single-use ticket the dashboard's embedded terminal (EmbeddedTerminal
    component) hands to `manage.py runtermd` over the WebSocket handshake,
    since a browser WebSocket can't carry a normal Authorization header.
    Re-runs the exact same _can_shell check the SSH gateway (sshd.py) and
    the connect-info endpoint above use -- the ticket is never issued for
    an environment/role combination that wouldn't be allowed a shell
    anyway, and the WS server independently re-validates it besides.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id)
        if not _can_shell(request.user, env):
            return _deny("Shell access is limited to owners/admins, or developers on non-production environments.")
        ticket = issue_ticket(str(request.user.id), str(env.id))
        if env.kind == "production" and env.project.workspace.owner_id != request.user.id:
            record("environment.production_shell_opened", env, actor=request.user)
            try:
                from notifications.utils import notify_project

                notify_project(env.project, "operator_message", f"{request.user.email} opened a terminal on production", f"A terminal was opened on production of {env.project.name}. It is recorded in the audit log.", "warning")
            except Exception:  # noqa: BLE001  (telling the owner must not block the terminal)
                pass
        return Response(
            {
                "ticket": ticket,
                "ws_url": settings.TERM_GATEWAY_PUBLIC_URL or f"ws://{settings.TERM_GATEWAY_HOST}:{settings.TERM_GATEWAY_PORT}/",
            }
        )


class EnvironmentConnectView(APIView):
    """
    POST /environments/{id}/connect/ -- docs/dev/17-connect-to-app.md.
    "Connect" -- one-click auto-login as admin into the deployed
    app -- requires the deployed app itself to cooperate with a signed-token
    handshake, and that handshake is necessarily different per stack
    (Odoo, Django, a generic Node app...). That per-stack piece isn't
    built yet -- this endpoint is the real extension point for it, and for
    now returns the environment's own URL so "Connect" already does
    something honest (open the app) rather than nothing.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).prefetch_related("domains"), pk=environment_id
        )
        domain = env.domains.filter(kind="default_subdomain").first() or env.domains.first()
        if not domain:
            return Response({"error": {"code": "no_domain", "message": "This environment has no domain yet."}}, status=409)
        record("environment.connect_requested", env, actor=request.user)
        return Response({"url": f"https://{domain.hostname}", "sso": False})


def _require_backup_access(user, project):
    from environments import backup_access

    backup_access.require_all(user, project)


class EnvironmentBackupListCreateView(generics.ListCreateAPIView):
    """docs/dev/04-api-reference.md: GET/POST /environments/{id}/backups/"""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = BackupRecordSerializer

    def _get_environment(self):
        return get_object_or_404(
            Environment.objects.for_user(self.request.user), pk=self.kwargs["environment_id"]
        )

    def get_queryset(self):
        from environments import backup_access

        env = self._get_environment()
        return backup_access.visible_backups(self.request.user, env.project, env.backups.all())

    def create(self, request, *args, **kwargs):
        from environments import backup_access

        env = self._get_environment()
        backup_access.require_all(request.user, env.project)
        if not _can_operate(request.user, env):
            return _deny("Only owners/admins can back up production. Developers can back up staging/development only.")
        if _subscription_locked(env.project):
            _raise_subscription_locked()
        try:
            backup_id = long_ops.run("backup", env, request.user)
        except long_ops.StillWorking:
            return Response({**_started(True), "message": "The backup has started. It appears in this list when it is ready."}, status=202)
        except BackupStorageError as exc:
            return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=400)
        except (NotImplementedError, RuntimeError) as exc:
            return Response({"error": {"code": "backup_engine_unavailable", "message": str(exc)}}, status=400)
        return Response(self.get_serializer(BackupRecord.objects.get(pk=backup_id)).data, status=status.HTTP_201_CREATED)


class BackupDownloadView(APIView):
    """GET /environments/backups/{id}/download/ -- the backup as a zip anyone can open (environments/backup_export.py)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, backup_id):
        env_ids = Environment.objects.for_user(request.user).values_list("id", flat=True)
        backup = get_object_or_404(BackupRecord.objects.select_related("environment__project"), pk=backup_id, environment_id__in=env_ids)
        from environments import backup_access

        if not backup_access.may_download(request.user, backup):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied(backup_access.HIDDEN_MESSAGE)
        record("backup.download_requested", backup, actor=request.user)
        if not backup.storage_key:
            return Response(
                {"error": {"code": "backup_file_not_available", "message": "This backup record exists, but no backup file was ever stored for it."}},
                status=501,
            )
        try:
            platform = PlatformConfig.objects.first()
            # Every storage holds ciphertext, so a direct link or the file itself would be useless to the customer: decrypt here.
            data = read_backup(platform, backup, get_backup_storage(platform))
        except BackupStorageError as exc:
            return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=503)
        from environments.backup_export import to_zip

        name = f"{slugify(backup.environment.project.name) or 'backup'}-{backup.environment.kind}-{backup.created_at:%Y%m%d-%H%M}.zip"
        return FileResponse(BytesIO(to_zip(data)), as_attachment=True, filename=name)


def _restore_response(request, backup, target, event):
    """Shared body of restore-to-staging and restore-to-production (environments/long_ops.py does the work, under the deploy lock)."""
    started = False
    try:
        long_ops.run("restore", target, request.user, backup_id=str(backup.id))
    except long_ops.StillWorking:
        started = True
    except EnvironmentLocked:
        # Another deploy/restore is already in progress on this exact
        # environment -- its own in-progress status is real and stays.
        return _locked_response()
    except BackupStorageError as exc:
        return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=503)
    except (NotImplementedError, RuntimeError) as exc:
        return _unavailable("backup_engine_unavailable", exc)
    record(event, backup, actor=request.user, target_environment_id=str(target.id))
    return Response({"restored": not started, "target_environment_id": str(target.id), **_started(started)}, status=202 if started else 200)


class BackupRestoreToStagingView(APIView):
    """
    POST /environments/backups/{id}/restore-to-staging/ -- restores a
    backup into a chosen staging environment via _execute_backup_restore()
    (a real engine.deploy() + engine.restore_data(), not a stub).
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, backup_id):
        env_ids = Environment.objects.for_user(request.user).values_list("id", flat=True)
        backup = get_object_or_404(BackupRecord.objects.select_related("environment__project"), pk=backup_id, environment_id__in=env_ids)
        _require_backup_access(request.user, backup.environment.project)
        target_id = request.data.get("target_environment_id")
        target = get_object_or_404(
            Environment.objects.for_user(request.user),
            pk=target_id,
            project=backup.environment.project,
            kind="staging",
        )
        if _subscription_locked(backup.environment.project):
            return _subscription_locked_response()
        return _restore_response(request, backup, target, "backup.restored_to_staging")


RESTORE_TO_PRODUCTION_PURPOSE = "restore_to_production"


class BackupRestoreToProductionRequestView(APIView):
    """
    POST /environments/backups/{id}/restore-to-production/request/ with
    {target_environment_id} -- the first step of restoring a backup onto a
    production environment. Only owners/admins may even request this; it
    sends a one-time code to the workspace owner's email (the account's
    "main user", regardless of who's requesting) and does nothing else
    until BackupRestoreToProductionConfirmView receives that code back.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, backup_id):
        env_ids = Environment.objects.for_user(request.user).values_list("id", flat=True)
        backup = get_object_or_404(BackupRecord.objects.select_related("environment__project__workspace"), pk=backup_id, environment_id__in=env_ids)
        _require_backup_access(request.user, backup.environment.project)
        serializer = RestoreOTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = get_object_or_404(
            Environment.objects.for_user(request.user),
            pk=serializer.validated_data["target_environment_id"],
            project=backup.environment.project,
            kind="production",
        )
        role = _project_role(request.user, backup.environment.project)
        if role not in PRODUCTION_DATA_ROLES:
            return _deny("Only owners/admins can restore a backup onto production.")
        if _subscription_locked(backup.environment.project):
            return _subscription_locked_response()

        owner = backup.environment.project.workspace.owner
        identifier = f"{backup.id}:{target.id}"
        code = generate_otp(RESTORE_TO_PRODUCTION_PURPOSE, identifier)
        brand = BrandConfig.objects.first()
        product_name = brand.product_name if brand else "Runcify"
        try:
            send_platform_email(
                owner.email,
                f"Confirm production restore on {product_name}",
                f"{request.user.email} requested restoring a backup onto the production "
                f"environment of project '{backup.environment.project.name}'.\n\n"
                f"Confirmation code: {code}\n\nThis code expires in 10 minutes. If you did not "
                f"expect this, do not share this code and remove the requester's access.",
            )
        except Exception:
            return Response(
                {"error": {"code": "email_delivery_failed", "message": "Could not send the confirmation code. Try again shortly."}},
                status=503,
            )
        record("backup.restore_to_production_requested", backup, actor=request.user, target_environment_id=str(target.id))
        return Response({"sent": True, "sent_to": owner.email})


class BackupRestoreToProductionConfirmView(APIView):
    """
    POST /environments/backups/{id}/restore-to-production/confirm/ with
    {target_environment_id, code} -- completes the restore requested via
    BackupRestoreToProductionRequestView once the workspace owner's code
    is supplied back.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, backup_id):
        env_ids = Environment.objects.for_user(request.user).values_list("id", flat=True)
        backup = get_object_or_404(BackupRecord.objects.select_related("environment__project"), pk=backup_id, environment_id__in=env_ids)
        _require_backup_access(request.user, backup.environment.project)
        serializer = RestoreOTPConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = get_object_or_404(
            Environment.objects.for_user(request.user),
            pk=serializer.validated_data["target_environment_id"],
            project=backup.environment.project,
            kind="production",
        )
        role = _project_role(request.user, backup.environment.project)
        if role not in PRODUCTION_DATA_ROLES:
            return _deny("Only owners/admins can restore a backup onto production.")

        identifier = f"{backup.id}:{target.id}"
        if not verify_otp(RESTORE_TO_PRODUCTION_PURPOSE, identifier, serializer.validated_data["code"]):
            return Response({"error": {"code": "invalid_code", "message": "That code is invalid or has expired."}}, status=400)

        return _restore_response(request, backup, target, "backup.restored_to_production")


IMPORT_TO_PRODUCTION_PURPOSE = "import_to_production"


class BackupInspectImportView(APIView):
    """
    POST /environments/{id}/backups/inspect-import/
    Uploads and inspects a database dump or archive (Odoo zip, Postgres custom dump,
    plain SQL, gzipped SQL, Runcify envelope).
    Validates file structure, safety, and compatibility, saves to temp storage,
    and returns inspection metadata + an import_token.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project__workspace"),
            pk=environment_id,
        )
        _require_backup_access(request.user, env.project)
        if not _can_operate(request.user, env):
            return _deny("You do not have permission to import backups for this environment.")
        if _subscription_locked(env.project):
            return _subscription_locked_response()

        uploaded_file = request.FILES.get("file")
        if not uploaded_file:
            return Response(
                {"error": {"code": "no_file_uploaded", "message": "No file was uploaded."}},
                status=400,
            )

        inspection = inspect_database_file(uploaded_file, uploaded_file.name, target_project=env.project)
        if not inspection["is_valid"]:
            return Response(
                {
                    "error": {
                        "code": "invalid_database_file",
                        "message": inspection["error"],
                        "details": inspection,
                    }
                },
                status=400,
            )

        import_token = save_temp_import(uploaded_file, uploaded_file.name, inspection)

        target_env_id = request.data.get("target_environment_id") or str(env.id)
        target_env = Environment.objects.for_user(request.user).filter(pk=target_env_id, project=env.project).first() or env

        return Response(
            {
                "valid": True,
                "import_token": import_token,
                "inspection": inspection,
                "target_environment": {
                    "id": str(target_env.id),
                    "name": target_env.branch,
                    "kind": target_env.kind,
                    "requires_otp": target_env.kind == "production",
                },
            }
        )


def _chunk_dir():
    from environments.db_inspection import TEMP_IMPORT_DIR

    return TEMP_IMPORT_DIR / "chunks"


def _chunk_meta(request, env, upload_id):
    meta = cache.get(f"chunk_upload:{upload_id}")
    if not meta or meta.get("environment") != str(env.id) or meta.get("user") != request.user.pk:
        return None
    return meta


from django.core.cache import cache  # noqa: E402


def max_import_bytes() -> int:
    platform = PlatformConfig.objects.first()
    return min(max(platform.max_import_gb if platform else 20, 1), 50) * 1024**3


class BackupChunkUploadView(APIView):
    """
    Upload a big dump in pieces, so a dropped connection costs one piece and not the whole file.

    POST   backups/upload/                    {filename, size}      -> {upload_id, chunk_size}
    PUT    backups/upload/<upload_id>/?index=N   raw bytes          -> {received, bytes}
    POST   backups/upload/<upload_id>/finish/                       -> same answer as inspect-import
    GET    backups/upload/<upload_id>/                              -> {received: [..], bytes}  (to resume)
    """

    permission_classes = [permissions.IsAuthenticated]
    CHUNK_SIZE = 2 * 1024 * 1024  # stays under Django's 2.5 MB request-body limit
    TTL = 6 * 3600

    def _env(self, request, environment_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id
        )
        _require_backup_access(request.user, env.project)
        return env

    def _guard(self, request, env):
        if not _can_operate(request.user, env):
            return _deny("You do not have permission to import backups for this environment.")
        if _subscription_locked(env.project):
            return _subscription_locked_response()
        return None

    def post(self, request, environment_id):
        import secrets as _secrets

        env = self._env(request, environment_id)
        denied = self._guard(request, env)
        if denied:
            return denied
        try:
            size = int(request.data.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        name = str(request.data.get("filename") or "").strip()[:200]
        if not name or size <= 0 or size > max_import_bytes():
            return Response(
                {"error": {"code": "invalid_upload", "message": "Give a file name and a size between 1 byte and 20 GB."}},
                status=400,
            )
        upload_id = _secrets.token_urlsafe(24)
        _chunk_dir().joinpath(upload_id).mkdir(parents=True, exist_ok=True)
        cache.set(
            f"chunk_upload:{upload_id}",
            {"environment": str(env.id), "user": request.user.pk, "filename": name, "size": size,
             "chunk_size": self.CHUNK_SIZE, "target": request.data.get("target_environment_id") or ""},
            timeout=self.TTL,
        )
        return Response({"upload_id": upload_id, "chunk_size": self.CHUNK_SIZE}, status=201)

    def get(self, request, environment_id, upload_id):
        env = self._env(request, environment_id)
        meta = _chunk_meta(request, env, upload_id)
        if not meta:
            return Response({"error": {"code": "upload_not_found", "message": "This upload has expired. Start again."}}, status=404)
        parts = sorted(int(p.name) for p in _chunk_dir().joinpath(upload_id).glob("*") if p.name.isdigit())
        total = sum(_chunk_dir().joinpath(upload_id, str(i)).stat().st_size for i in parts)
        return Response({"received": parts, "bytes": total, "size": meta["size"], "chunk_size": meta["chunk_size"]})

    def put(self, request, environment_id, upload_id):
        env = self._env(request, environment_id)
        denied = self._guard(request, env)
        if denied:
            return denied
        meta = _chunk_meta(request, env, upload_id)
        if not meta:
            return Response({"error": {"code": "upload_not_found", "message": "This upload has expired. Start again."}}, status=404)
        try:
            index = int(request.query_params.get("index", ""))
        except ValueError:
            index = -1
        pieces = -(-meta["size"] // meta["chunk_size"])
        if index < 0 or index >= pieces:
            return Response({"error": {"code": "invalid_chunk", "message": "That piece number is out of range."}}, status=400)
        body = request.body
        expected = meta["chunk_size"] if index < pieces - 1 else meta["size"] - meta["chunk_size"] * (pieces - 1)
        if len(body) != expected:
            return Response(
                {"error": {"code": "invalid_chunk", "message": f"Piece {index} should be {expected} bytes, got {len(body)}."}},
                status=400,
            )
        _chunk_dir().joinpath(upload_id, str(index)).write_bytes(body)
        done = sum(1 for p in _chunk_dir().joinpath(upload_id).glob("*") if p.name.isdigit())
        return Response({"received": index, "pieces_done": done, "pieces_total": pieces})


class BackupChunkFinishView(BackupChunkUploadView):
    def post(self, request, environment_id, upload_id):
        import shutil

        env = self._env(request, environment_id)
        denied = self._guard(request, env)
        if denied:
            return denied
        meta = _chunk_meta(request, env, upload_id)
        if not meta:
            return Response({"error": {"code": "upload_not_found", "message": "This upload has expired. Start again."}}, status=404)
        folder = _chunk_dir() / upload_id
        pieces = -(-meta["size"] // meta["chunk_size"])
        missing = [i for i in range(pieces) if not (folder / str(i)).exists()]
        if missing:
            return Response(
                {"error": {"code": "upload_incomplete", "message": f"{len(missing)} piece(s) are still missing.", "details": {"missing": missing[:50]}}},
                status=400,
            )
        joined = folder / "joined.bin"
        with open(joined, "wb") as out:
            for i in range(pieces):
                with open(folder / str(i), "rb") as part:
                    shutil.copyfileobj(part, out, 1024 * 1024)
        try:
            with open(joined, "rb") as fh:
                inspection = inspect_database_file(fh, meta["filename"], target_project=env.project)
                if not inspection["is_valid"]:
                    return Response(
                        {"error": {"code": "invalid_database_file", "message": inspection["error"], "details": inspection}},
                        status=400,
                    )
                import_token = save_temp_import(fh, meta["filename"], inspection)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            cache.delete(f"chunk_upload:{upload_id}")
        target_env = (
            Environment.objects.for_user(request.user).filter(pk=meta["target"] or env.pk, project=env.project).first() or env
        )
        return Response(
            {
                "valid": True,
                "import_token": import_token,
                "inspection": inspection,
                "target_environment": {
                    "id": str(target_env.id), "name": target_env.branch, "kind": target_env.kind,
                    "requires_otp": target_env.kind == "production",
                },
            }
        )


class BackupImportToProductionRequestView(APIView):
    """
    POST /environments/{id}/backups/import-to-production/request/
    Sends a 6-digit confirmation code to the workspace owner before
    overwriting the live production database with an imported backup.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project__workspace"),
            pk=environment_id,
        )
        _require_backup_access(request.user, env.project)
        serializer = BackupImportOTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target = get_object_or_404(
            Environment.objects.for_user(request.user),
            pk=serializer.validated_data["target_environment_id"],
            project=env.project,
            kind="production",
        )
        role = _project_role(request.user, env.project)
        if role not in PRODUCTION_DATA_ROLES:
            return _deny("Only owners/admins can import a database onto production.")
        if _subscription_locked(env.project):
            return _subscription_locked_response()

        import_token = serializer.validated_data["import_token"]
        temp_data = get_temp_import(import_token)
        if not temp_data:
            return Response(
                {"error": {"code": "import_expired", "message": "Import session has expired or is invalid. Please re-upload the file."}},
                status=400,
            )

        _, inspection = temp_data
        owner = env.project.workspace.owner
        identifier = f"{import_token}:{target.id}"
        code = generate_otp(IMPORT_TO_PRODUCTION_PURPOSE, identifier)

        brand = BrandConfig.objects.first()
        product_name = brand.product_name if brand else "Runcify"
        try:
            type_label = inspection.get("detected_type_label", "database archive")
            size_mb = inspection.get("size_bytes", 0) / 1e6
            send_platform_email(
                owner.email,
                f"Confirm production database import on {product_name}",
                f"{request.user.email} requested importing a database ({type_label}, {size_mb:.1f} MB) onto the "
                f"production environment of project '{env.project.name}'.\n\n"
                f"Confirmation code: {code}\n\nThis code expires in 10 minutes. If you did not "
                f"expect this, do not share this code and remove the requester's access.",
            )
        except Exception:
            return Response(
                {"error": {"code": "email_delivery_failed", "message": "Could not send the confirmation code. Try again shortly."}},
                status=503,
            )
        record("backup.import_to_production_requested", env, actor=request.user, target_environment_id=str(target.id))
        return Response({"sent": True, "sent_to": owner.email})


class BackupImportExecuteView(APIView):
    """
    POST /environments/{id}/backups/import-execute/
    Executes database import into target environment (staging/development, or production
    with verified OTP).
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project__workspace"),
            pk=environment_id,
        )
        _require_backup_access(request.user, env.project)
        serializer = BackupImportExecuteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target = get_object_or_404(
            Environment.objects.for_user(request.user),
            pk=serializer.validated_data["target_environment_id"],
            project=env.project,
        )

        role = _project_role(request.user, env.project)
        if target.kind == "production":
            if role not in PRODUCTION_DATA_ROLES:
                return _deny("Only owners/admins can import a database onto production.")
        else:
            if not _can_operate(request.user, target):
                return _deny("You do not have permission to import a database into this environment.")

        if _subscription_locked(env.project):
            return _subscription_locked_response()

        import_token = serializer.validated_data["import_token"]
        temp_data = get_temp_import(import_token)
        if not temp_data:
            return Response(
                {"error": {"code": "import_expired", "message": "Import session has expired or is invalid. Please re-upload the file."}},
                status=400,
            )

        file_path, inspection = temp_data

        if target.kind == "production":
            code = serializer.validated_data.get("code", "").strip()
            identifier = f"{import_token}:{target.id}"
            if not verify_otp(IMPORT_TO_PRODUCTION_PURPOSE, identifier, code):
                return Response({"error": {"code": "invalid_code", "message": "That code is invalid or has expired."}}, status=400)

        from environments import editions

        blocked = editions.mismatch_message(inspection.get("edition") or editions.sniff(file_path), target.project)
        if blocked:
            return Response({"error": {"code": "edition_mismatch", "message": blocked}}, status=409)
        blocked = target.project.stack == "odoo" and editions.version_message(editions.sniff_version(file_path), target.project)
        if blocked:
            return Response({"error": {"code": "version_mismatch", "message": blocked}}, status=409)

        try:
            payload = prepare_restore_payload(file_path, inspection, target.project)
        except Exception as exc:
            return Response({"error": {"code": "payload_preparation_failed", "message": str(exc)}}, status=400)

        platform = PlatformConfig.objects.first()
        try:
            storage = get_backup_storage(platform)
            storage_key, size_bytes = storage.save(target, payload)
        except BackupStorageError as exc:
            return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=503)

        backup = BackupRecord.objects.create(
            environment=target,
            kind="imported",
            storage_key=storage_key,
            size_bytes=size_bytes,
            checksum=checksum(payload),
        )

        started = False
        try:
            long_ops.run("import", target, request.user, backup_id=str(backup.id))
        except long_ops.StillWorking:
            started = True
        except EnvironmentLocked:
            return _locked_response()
        except Exception as exc:
            return _unavailable("import_engine_unavailable", exc)
        finally:
            delete_temp_import(import_token)

        record("backup.imported", backup, actor=request.user, target_environment_id=str(target.id))
        return Response({"imported": not started, "target_environment_id": str(target.id), "backup_id": str(backup.id), **_started(started)}, status=202 if started else 200)



class EnvironmentSecretListCreateView(generics.ListCreateAPIView):
    """GET/POST /environments/{id}/secrets/ -- encrypted environment variables."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = SecretSerializer

    def _get_environment(self):
        return get_object_or_404(Environment.objects.for_user(self.request.user).select_related("project__workspace"), pk=self.kwargs["environment_id"])

    def get_queryset(self):
        return self._get_environment().secrets.order_by("key")

    def create(self, request, *args, **kwargs):
        env = self._get_environment()
        if not _can_operate(request.user, env):
            return _deny("Only owners/admins can manage production variables. Developers can manage staging/development variables.")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        secret, created = Secret.objects.update_or_create(
            environment=env,
            key=serializer.validated_data["key"],
            defaults={"value": serializer.validated_data.get("value", "")},
        )
        try:
            _sync_environment_secrets(env)
        except (NotImplementedError, RuntimeError) as exc:
            return Response({"error": {"code": "secret_sync_unavailable", "message": str(exc)}}, status=503)
        record("environment.secret_added" if created else "environment.secret_updated", env, actor=request.user, key=secret.key)
        return Response(SecretSerializer(secret).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class EnvironmentSecretDeleteView(generics.DestroyAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = SecretSerializer

    def get_object(self):
        env = get_object_or_404(Environment.objects.for_user(self.request.user).select_related("project__workspace"), pk=self.kwargs["environment_id"])
        if not _can_operate(self.request.user, env):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Only owners/admins can manage production variables. Developers can manage staging/development variables.")
        return get_object_or_404(env.secrets, pk=self.kwargs["secret_id"])

    def perform_destroy(self, instance):
        env = instance.environment
        key = instance.key
        instance.delete()
        try:
            _sync_environment_secrets(env)
        except (NotImplementedError, RuntimeError) as exc:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"error": {"code": "secret_sync_unavailable", "message": str(exc)}})
        record("environment.secret_removed", env, actor=self.request.user, key=key)


def _check_new_domain(env, domain):
    """Often the DNS record already exists: then the domain goes live without pressing Verify."""
    from environments import dnscheck

    default = env.domains.filter(kind="default_subdomain").first()
    ok, message = dnscheck.check(domain.hostname, default.hostname if default else "", env.server.hostname_or_ip if env.server_id else "")
    domain.dns_ok, domain.dns_message, domain.dns_checked_at = ok, message, datetime.now(timezone.utc)
    domain.save(update_fields=["dns_ok", "dns_message", "dns_checked_at"])
    if ok:
        long_ops.routes_changed(env)


class EnvironmentDomainListCreateView(generics.ListCreateAPIView):
    """
    docs/dev/15-custom-domains.md: GET/POST /environments/{id}/domains/.
    The default_subdomain Domain (created at project-creation time) always
    appears in the list; POST adds an additional custom one.
    """

    permission_classes = [permissions.IsAuthenticated]

    def _get_environment(self):
        return get_object_or_404(
            Environment.objects.for_user(self.request.user).select_related("project__workspace"), pk=self.kwargs["environment_id"]
        )

    def get_serializer_class(self):
        return CustomDomainCreateSerializer if self.request.method == "POST" else DomainSerializer

    def get_queryset(self):
        return self._get_environment().domains.all()

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        env = self._get_environment()
        if _project_role(request.user, env.project) not in ADMIN_ROLES:
            return _deny("Only owners/admins can add custom domains.")
        domain = Domain.objects.create(
            environment=env, hostname=serializer.validated_data["hostname"], kind="custom"
        )
        record("domain.added", domain, actor=request.user)
        _check_new_domain(env, domain)
        output = DomainSerializer(domain)
        return Response(output.data, status=status.HTTP_201_CREATED)


class EnvironmentDomainDeleteView(generics.DestroyAPIView):
    """DELETE /environments/{environment_id}/domains/{domain_id}/ -- custom domains only, the default subdomain can't be removed."""

    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        env = get_object_or_404(
            Environment.objects.for_user(self.request.user).select_related("project__workspace"), pk=self.kwargs["environment_id"]
        )
        if _project_role(self.request.user, env.project) not in ADMIN_ROLES:
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Only owners/admins can remove custom domains.")
        domain = get_object_or_404(env.domains, pk=self.kwargs["domain_id"])
        if domain.kind == "default_subdomain":
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"error": "The default subdomain cannot be removed."})
        return domain

    def perform_destroy(self, instance):
        record("domain.removed", instance, actor=self.request.user, hostname=instance.hostname)
        env = instance.environment
        instance.delete()
        long_ops.routes_changed(env)


class DomainSSLUploadView(APIView):
    """
    POST /environments/{environment_id}/domains/{domain_id}/ssl/ -- upload
    a customer-provided certificate + private key for a custom domain,
    instead of the default automatic Let's Encrypt issuance. The default
    subdomain can't take a custom certificate (there's nothing customer-
    owned to attach it to).
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id, domain_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id
        )
        if _project_role(request.user, env.project) not in ADMIN_ROLES:
            return _deny("Only owners/admins can manage domain SSL certificates.")
        domain = get_object_or_404(env.domains, pk=domain_id)
        if domain.kind != "custom":
            return Response(
                {"error": {"code": "not_custom_domain", "message": "Only a custom domain can take an uploaded certificate."}},
                status=400,
            )
        serializer = CustomSSLUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        domain.custom_certificate_pem = serializer.validated_data["certificate_pem"]
        domain.custom_private_key_pem = serializer.validated_data["private_key_pem"]
        domain.ssl_source = "custom"
        domain.ssl_status = "active"
        domain.custom_ssl_uploaded_at = datetime.now(timezone.utc)
        domain.save(update_fields=["custom_certificate_pem", "custom_private_key_pem", "ssl_source", "ssl_status", "custom_ssl_uploaded_at"])
        record("domain.custom_ssl_uploaded", domain, actor=request.user)
        long_ops.routes_changed(env)
        return Response(DomainSerializer(domain).data)


class DomainSSLResetToAutoView(APIView):
    """POST .../domains/{domain_id}/ssl/reset/ -- drop the uploaded certificate and go back to automatic SSL."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id, domain_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id
        )
        if _project_role(request.user, env.project) not in ADMIN_ROLES:
            return _deny("Only owners/admins can manage domain SSL certificates.")
        domain = get_object_or_404(env.domains, pk=domain_id)
        domain.custom_certificate_pem = ""
        domain.custom_private_key_pem = ""
        domain.ssl_source = "auto"
        domain.ssl_status = "pending"
        domain.custom_ssl_uploaded_at = None
        domain.save(update_fields=["custom_certificate_pem", "custom_private_key_pem", "ssl_source", "ssl_status", "custom_ssl_uploaded_at"])
        record("domain.custom_ssl_removed", domain, actor=request.user)
        long_ops.routes_changed(env)
        return Response(DomainSerializer(domain).data)


class ProjectDevelopmentEnvironmentCreateView(APIView):
    """
    POST /projects/{id}/environments/development/ -- docs/dev/18-
    development-environments.md. Unlike staging, a development environment
    starts **empty** -- no data is copied in from production. It's sized
    off the plan's staging resources (no dedicated "development" tier for
    MVP) and placed the same way any other environment is.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, project_id):
        project = get_object_or_404(
            Project.objects.alive().for_user(request.user).select_related("subscription__plan"),
            pk=project_id,
        )
        role = _project_role(request.user, project)
        if role not in (*ADMIN_ROLES, "developer"):
            return _deny("Only owners/admins/developers can create development environments.")
        if _subscription_locked(project):
            return _subscription_locked_response()
        plan = getattr(getattr(project, "subscription", None), "plan", None)
        if plan is not None and not plan.dev_instances_allowed:
            return Response({"error": {"code": "dev_not_offered", "message": "Your plan lists development branches but does not build them as running environments. Upgrade the plan to build them."}}, status=403)
        serializer = DevelopmentEnvironmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        branch = serializer.validated_data["branch"]
        source_branch = serializer.validated_data["source_branch"]

        if not Environment.objects.filter(project=project, branch=source_branch).exists():
            return Response(
                {"error": {"code": "unknown_source_branch", "message": "Choose an existing production, staging, or development branch as the source."}},
                status=400,
            )

        if Environment.objects.filter(project=project, kind="development", branch=branch).exists():
            return Response(
                {"error": {"code": "already_exists", "message": "A development environment for this branch already exists."}},
                status=409,
            )

        # A development environment always tracks a real GitHub branch -- this
        # isn't optional, so we only skip the actual API call when the
        # project has no real GitHub installation yet (manual-* placeholder
        # repos from before GitHub Connect was wired to project creation).
        gh = getattr(project, "github_installation", None)
        if not gh:
            return Response({"error": {"code": "no_github_repo", "message": "Connect a GitHub repository to this project before creating branches."}}, status=409)
        if not gh.installation_id.startswith("manual-"):
            try:
                create_branch_from_source(
                    installation_id=gh.installation_id,
                    repo_full_name=gh.repo_full_name,
                    source_branch=source_branch,
                    new_branch=branch,
                )
            except GitHubIntegrationError as exc:
                return Response({"error": {"code": "github_branch_create_failed", "message": str(exc)}}, status=503)

        subscription = getattr(project, "subscription", None)
        if not subscription:
            return Response({"error": {"code": "no_subscription", "message": "This project has no active plan."}}, status=409)

        try:
            server = select_server_for_environment(project.workspace, subscription.plan, "staging", _project_region(project), project=project)
        except NoCapacityAvailable as exc:
            return Response({"error": {"code": "no_capacity", "message": str(exc)}}, status=409)

        env = Environment.objects.create(project=project, kind="development", branch=branch, server=server)
        platform = PlatformConfig.objects.first()
        development_database_mode = getattr(platform, "development_database_mode", "separate_empty")
        if development_database_mode == "none":
            env.db_ref = "none"
            env.save(update_fields=["db_ref"])
        from branding.domains import default_environment_domain
        from projects import addresses

        # Before the first deploy: the container gets its address when it is created.
        Domain.objects.create(environment=env, hostname=addresses.unique_hostname(addresses.label_for(project, env.kind, branch), default_environment_domain()))
        if development_database_mode == "copy_from_source":
            try:
                _seed_environment_from_production(env, request.user)
            except EnvironmentLocked:
                return _locked_response()
            except BackupStorageError as exc:
                return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=503)
            except (NotImplementedError, RuntimeError) as exc:
                return _unavailable("backup_engine_unavailable", exc)

        record(
            "environment.created",
            env,
            actor=request.user,
            kind="development",
            branch=branch,
            source_branch=source_branch,
            development_database_mode=development_database_mode,
        )
        return Response(EnvironmentSerializer(env).data, status=status.HTTP_201_CREATED)


class ProjectStagingEnvironmentCreateView(APIView):
    """
    POST /projects/{id}/environments/staging/ -- add a staging environment
    with any name, beyond the plan's included count. Billing-sensitive (it
    changes Subscription.extra_staging_count, which drives metered
    billing via billing.tasks.nightly_reconciliation), so owner/admin only,
    unlike development environments which any developer can create.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, project_id):
        project = get_object_or_404(
            Project.objects.alive().for_user(request.user).select_related("subscription__plan"),
            pk=project_id,
        )
        role = _project_role(request.user, project)
        if role not in ADMIN_ROLES:
            return _deny("Only owners/admins can add staging environments.")

        subscription = getattr(project, "subscription", None)
        if not subscription:
            return Response({"error": {"code": "no_subscription", "message": "This project has no active plan."}}, status=409)
        if _subscription_locked(project):
            return _subscription_locked_response()

        serializer = StagingEnvironmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        branch = serializer.validated_data["branch"]

        if Environment.objects.filter(project=project, branch=branch).exists():
            return Response(
                {"error": {"code": "already_exists", "message": "An environment with this name already exists on this project."}},
                status=409,
            )

        current_staging_count = Environment.objects.filter(project=project, kind="staging").count()
        extra_after = current_staging_count + 1 - subscription.plan.included_staging_count
        # Plan.max_extra_staging_count -- same per-plan ceiling concept as
        # billing/views.py's SubscriptionAddOnView (max_extra_ram_gb/
        # max_extra_storage_gb). 0 means this plan doesn't offer paid extra
        # staging at all.
        plan = subscription.plan
        if extra_after > plan.max_extra_staging_count:
            return Response(
                {"error": {"code": "staging_quota_exceeded", "message": (
                    f"'{plan.name}' offers at most {plan.max_extra_staging_count} paid extra staging environment"
                    f"{'s' if plan.max_extra_staging_count != 1 else ''} beyond the {plan.included_staging_count} included. "
                    "Upgrade your plan for more, or remove one first."
                    if plan.max_extra_staging_count else
                    f"'{plan.name}' doesn't offer extra staging environments beyond the {plan.included_staging_count} included. Upgrade your plan to add more."
                )}},
                status=409,
            )

        # A staging environment always tracks a real GitHub branch, forked
        # from production's current default branch -- new staging is never
        # empty of code, same rule development branches already follow.
        gh = getattr(project, "github_installation", None)
        if not gh:
            return Response({"error": {"code": "no_github_repo", "message": "Connect a GitHub repository to this project before adding staging environments."}}, status=409)
        if not gh.installation_id.startswith("manual-"):
            try:
                create_branch_from_source(
                    installation_id=gh.installation_id,
                    repo_full_name=gh.repo_full_name,
                    source_branch=gh.default_branch,
                    new_branch=branch,
                )
            except GitHubIntegrationError as exc:
                # Matches projects/serializers.py's ProjectCreateSerializer:
                # the branch can already exist on GitHub without Runcify
                # ever having an Environment for it -- most commonly a
                # retry after this same request failed at a *later* step
                # (e.g. the pre-migration backup below) but had already
                # created the branch on its first attempt. Reusing it
                # rather than 503ing is what makes a retry actually work
                # instead of getting stuck failing the same way forever.
                if "already exists" not in str(exc):
                    return Response({"error": {"code": "github_branch_create_failed", "message": str(exc)}}, status=503)

        try:
            server = select_server_for_environment(project.workspace, subscription.plan, "staging", _project_region(project), project=project)
        except NoCapacityAvailable as exc:
            return Response({"error": {"code": "no_capacity", "message": str(exc)}}, status=409)

        # Real, immediate charge for this one extra environment -- same
        # reasoning as billing/views.py's SubscriptionAddOnView. Before
        # this, extra staging was only ever billed by billing/tasks.py's
        # nightly overage job, which let a customer add one, use it, and
        # delete it again before ever actually being charged. Only charges
        # a subscription that's actually live-billed (has a real Stripe
        # subscription) -- adding staging during a trial stays free, same
        # as it always was; that period's usage still gets swept up
        # honestly once the trial converts and the nightly job runs.
        charged_cents = 0
        if extra_after > 0 and subscription.provider_subscription_id and subscription.status in ["active", "past_due", "grace", "suspended"]:
            from billing.providers.registry import card_provider_slug, get_provider
            from billing.pricing import rule_price
            from billing.tasks import bill_extras

            charged_cents = rule_price("staging_environment", plan.stack, subscription.billing_period == "annual")
            if charged_cents > 0:
                try:
                    provider = get_provider(card_provider_slug(subscription))
                    provider.charge_addon_now(
                        subscription, description=f"Extra staging environment: {branch}", amount_cents=charged_cents,
                    )
                except Exception as exc:
                    return Response({"error": {"code": "payment_failed", "message": str(exc)}}, status=402)
                bill_extras(subscription)  # what they already had, if this period is not billed yet
                # Prevents billing/tasks.py's nightly job from also billing
                # this same period for the extra staging this immediate
                # charge already covered.
                subscription.extra_usage_billed_through = subscription.current_period_end or datetime.now(timezone.utc)
                subscription.save(update_fields=["extra_usage_billed_through"])

        env = Environment.objects.create(project=project, kind="staging", branch=branch, server=server)

        from branding.domains import default_environment_domain

        brand_domain = default_environment_domain()
        from projects import addresses

        Domain.objects.create(environment=env, hostname=addresses.unique_hostname(addresses.label_for(project, env.kind, branch), brand_domain))

        # New staging always gets production's latest data -- never starts
        # empty, unlike a development environment.
        try:
            _seed_environment_from_production(env, request.user)
        except EnvironmentLocked:
            return _locked_response()
        except BackupStorageError as exc:
            return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=503)
        except (NotImplementedError, RuntimeError) as exc:
            return _unavailable("backup_engine_unavailable", exc)

        _recompute_extra_staging(project)

        record("environment.created", env, actor=request.user, kind="staging", branch=branch, charged_cents=charged_cents)
        return Response(EnvironmentSerializer(env).data, status=status.HTTP_201_CREATED)


class EnvironmentDeleteView(generics.DestroyAPIView):
    """DELETE /environments/{id}/ -- staging and development environments
    only; production is permanent for a project's lifetime."""

    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        env = get_object_or_404(Environment.objects.for_user(self.request.user).select_related("project"), pk=self.kwargs["environment_id"])
        if env.kind not in ("development", "staging"):
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"error": "Only staging and development environments can be deleted."})
        role = _project_role(self.request.user, env.project)
        if role not in ADMIN_ROLES:
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Only owners/admins can remove staging/development environments.")
        return env

    def perform_destroy(self, instance):
        get_engine().delete(instance)
        github_branch_status = _delete_github_branch(instance.project, instance.branch)
        record(
            "environment.deleted",
            instance,
            actor=self.request.user,
            kind=instance.kind,
            branch=instance.branch,
            github_branch_status=github_branch_status,
        )
        project = instance.project
        instance.delete()
        if instance.kind == "staging":
            _recompute_extra_staging(project)


class EnvironmentRefreshFromProductionView(APIView):
    """
    POST /environments/{id}/refresh-from-production/ -- docs/dev/06-odoo-
    pipeline.md's "refresh staging from production" + dev/20-staging-
    refresh.md. Only valid on a `staging` environment: snapshot production,
    rebuild staging from that snapshot, restore the real dumped data into
    it, then neutralize (Odoo stack only -- see
    deployment_engine/adapter.py's DeploymentEngine.neutralize) so nothing
    copied in from production can fire for real from staging.

    This response's "neutralized" list used to be a hardcoded set of
    strings claiming outgoing mail/cron/payment keys/webhooks were
    neutralized on every refresh, regardless of stack or whether anything
    actually ran -- it was never wired to a real action. It now reports
    what genuinely happened: Odoo's own real `odoo neutralize` command for
    the Odoo stack (confirmed: sets ir_config_parameter's
    "database.is_neutralized", which Odoo's own payment/mail/iap modules
    check); a project's own configured ProjectRuntimeConfig.
    staging_scrub_sql for any other stack, if set (Runcify still has no
    generic way to know an arbitrary customer schema's own PII columns,
    so this is an explicit customer opt-in, not automatic); or an honest
    "not applicable" when neither applies.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        staging = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project"), pk=environment_id
        )
        if staging.kind != "staging":
            return Response({"error": {"code": "not_staging", "message": "Only a staging environment can be refreshed from production."}}, status=400)

        production = Environment.objects.filter(project=staging.project, kind="production").first()
        if not production:
            return Response({"error": {"code": "no_production", "message": "This project has no production environment."}}, status=409)
        if _subscription_locked(staging.project):
            return _subscription_locked_response()

        # Snapshot production, rebuild staging from it, restore the real
        # dumped data, then neutralize -- the same real logic new-staging-
        # creation and promote-to-staging use, see
        # _seed_environment_from_production (which itself calls
        # engine.neutralize() right after restore_data()).
        try:
            source_backup_id, started = _seed_environment_from_production(staging, request.user)
        except EnvironmentLocked:
            return _locked_response()
        except BackupStorageError as exc:
            return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=503)
        except (NotImplementedError, RuntimeError) as exc:
            return _unavailable("backup_engine_unavailable", exc)

        scrub_sql = getattr(getattr(staging.project, "runtime_config", None), "staging_scrub_sql", "") or ""
        if staging.project.stack == "odoo":
            neutralized = ["database.is_neutralized flag set (Odoo's real `odoo neutralize` command)", "non-essential scheduled actions (ir.cron) deactivated"]
            neutralization_note = "Odoo's own database-level neutralization ran for real."
        elif scrub_sql.strip():
            neutralized = ["staging_scrub_sql applied (your own configured SQL)"]
            neutralization_note = "Your project's configured staging_scrub_sql ran against this environment's database."
        else:
            neutralized = []
            neutralization_note = (
                "No generic database-level neutralization exists for this stack -- your app can check the "
                "RUNCIFY_ENVIRONMENT_KIND environment variable (set to 'staging' here) to disable real "
                "integrations itself, or set ProjectRuntimeConfig.staging_scrub_sql to have Runcify run your "
                "own SQL here on every refresh."
            )
        record(
            "environment.refreshed_from_production",
            staging,
            actor=request.user,
            source_backup_id=source_backup_id,
            neutralized=neutralized,
        )
        return Response(
            {
                **_started(started),
                "refreshed": not started,
                "source_backup_id": source_backup_id,
                "neutralization_note": neutralization_note,
                "neutralized": neutralized,
            }
        )


class EnvironmentCopyDataView(APIView):
    """
    POST /environments/{id}/copy-data/ {source_environment_id} -- replaces this staging or development environment's data with a copy of
    another environment of the same project. A safety backup of this environment is taken first. Production can be the source, never the
    target: replacing live data stays with restore and import, which ask the owner for an e-mailed code.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        from environments import backup_access

        target = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id)
        source = get_object_or_404(Environment.objects.for_user(request.user), pk=request.data.get("source_environment_id"), project=target.project)
        if target.kind == "production":
            return Response({"error": {"code": "production_target", "message": "Production's data is only replaced by a restore or an import."}}, status=400)
        if source.pk == target.pk:
            return Response({"error": {"code": "same_environment", "message": "Choose another environment to copy from."}}, status=400)
        if not _can_operate(request.user, target):
            return _deny("You cannot change this environment.")
        if source.kind == "production":
            # The same rule the role table states: production's data is the owner's to hand out.
            if _project_role(request.user, target.project) not in PRODUCTION_DATA_ROLES and not request.user.is_superuser:
                return _deny("Only the project owner can copy production's data.")
        else:
            backup_access.require_all(request.user, target.project)
        if _subscription_locked(target.project):
            return _subscription_locked_response()
        for env in (source, target):
            if not env.container_ref:
                return Response({"error": {"code": "not_deployed", "message": f"{env.branch} has never been deployed."}}, status=409)
        started, safety = False, None
        try:
            safety = long_ops.run("copy", target, request.user, source_id=str(source.pk))
        except long_ops.StillWorking:
            started = True
        except EnvironmentLocked:
            return _locked_response()
        except BackupStorageError as exc:
            return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=503)
        except (NotImplementedError, RuntimeError) as exc:
            return _unavailable("copy_failed", exc)
        record("environment.data_copied", target, actor=request.user, source=source.branch)
        return Response({"copied": not started, "safety_backup_id": safety, **_started(started)}, status=202 if started else 200)


class EnvironmentMoveView(APIView):
    """
    POST /environments/{id}/move/ -- drag-and-drop
    promote/demote between development and staging. Body:
    {"to_kind": "staging" | "development"}. The git branch never changes
    either direction -- only `Environment.kind` does. Promoting to staging
    additionally refreshes the database from production's latest (the same
    real pipeline "refresh from production" and new-staging-creation use):
    code carries over as-is, but data does not merge in from whatever the
    development environment had -- it's replaced with production's latest,
    matching how a promotion should behave for any staged rollout. Demoting to development makes
    no destructive database change (development environments are allowed
    to start with whatever data they already have).
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        env = get_object_or_404(
            Environment.objects.for_user(request.user).select_related("project__workspace", "project__subscription__plan"),
            pk=environment_id,
        )
        to_kind = request.data.get("to_kind")
        if to_kind not in ("staging", "development"):
            return Response({"error": {"code": "invalid_to_kind", "message": "to_kind must be 'staging' or 'development'."}}, status=400)
        if env.kind not in ("staging", "development"):
            return Response({"error": {"code": "production_immutable", "message": "Production cannot be moved."}}, status=400)
        if env.kind == to_kind:
            return Response({"error": {"code": "no_change", "message": f"This environment is already {to_kind}."}}, status=400)

        project = env.project
        role = _project_role(request.user, project)
        if role not in ADMIN_ROLES:
            return _deny("Only owners/admins can move environments between staging and development.")
        if _subscription_locked(project):
            return _subscription_locked_response()

        if to_kind == "staging":
            subscription = getattr(project, "subscription", None)
            if not subscription:
                return Response({"error": {"code": "no_subscription", "message": "This project has no active plan."}}, status=409)
            current_staging_count = Environment.objects.filter(project=project, kind="staging").count()
            extra_after = current_staging_count + 1 - subscription.plan.included_staging_count
            if extra_after > 3:
                return Response(
                    {"error": {"code": "staging_quota_exceeded", "message": "You can have at most 3 paid extra staging environments per project. Remove one before promoting another."}},
                    status=409,
                )

        previous_kind = env.kind
        env.kind = to_kind
        env.save(update_fields=["kind"])

        source_backup_id = None
        if to_kind == "staging":
            try:
                source_backup_id, _ = _seed_environment_from_production(env, request.user)
            except EnvironmentLocked:
                return _locked_response()
            except BackupStorageError as exc:
                # Don't leave a half-promoted environment if seeding fails.
                env.kind = previous_kind
                env.save(update_fields=["kind"])
                return Response({"error": {"code": "backup_storage_unavailable", "message": _storage_message(exc)}}, status=503)
            except (NotImplementedError, RuntimeError) as exc:
                env.kind = previous_kind
                env.save(update_fields=["kind"])
                return _unavailable("backup_engine_unavailable", exc)

        _recompute_extra_staging(project)

        record(
            "environment.moved",
            env,
            actor=request.user,
            from_kind=previous_kind,
            to_kind=to_kind,
            source_backup_id=source_backup_id,
        )
        return Response(EnvironmentSerializer(env).data)


class EnvironmentMergeView(APIView):
    """
    POST /environments/{id}/merge/ with {target_environment_id, strategy}
    -- strategy is "merge" (default, a merge commit via the Compare API) or
    "rebase" (opens/reuses a PR and merges it with merge_method=rebase,
    since GitHub's REST API has no branch-to-branch rebase outside a PR).
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, environment_id):
        source = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id)
        target_id = request.data.get("target_environment_id")
        strategy = request.data.get("strategy", "merge")
        if strategy not in ["merge", "rebase"]:
            return Response({"error": {"code": "invalid_strategy", "message": "strategy must be 'merge' or 'rebase'."}}, status=400)
        target = get_object_or_404(Environment.objects.for_user(request.user), pk=target_id, project=source.project)
        role = _project_role(request.user, source.project)
        if role not in ADMIN_ROLES:
            return _deny("Only owners/admins can merge branches.")
        if _subscription_locked(source.project):
            return _subscription_locked_response()
        if source.id == target.id:
            return Response({"error": {"code": "same_branch", "message": "Choose two different branches to merge."}}, status=400)
        gh = getattr(source.project, "github_installation", None)
        if not gh or gh.installation_id.startswith("manual-"):
            return Response({"error": {"code": "github_not_connected", "message": "Connect a real GitHub repository before merging branches."}}, status=409)
        try:
            if strategy == "rebase":
                result = rebase_branch(
                    installation_id=gh.installation_id,
                    repo_full_name=gh.repo_full_name,
                    base_branch=target.branch,
                    head_branch=source.branch,
                )
            else:
                result = merge_branch(
                    installation_id=gh.installation_id,
                    repo_full_name=gh.repo_full_name,
                    base_branch=target.branch,
                    head_branch=source.branch,
                )
            head = branch_head(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, branch=target.branch)
        except GitHubIntegrationError as exc:
            code = "github_rebase_failed" if strategy == "rebase" else "github_merge_failed"
            return Response({"error": {"code": code, "message": str(exc)}}, status=503)

        deployment = trigger_deployment(
            target,
            commit_sha=head["sha"],
            triggered_by="manual",
            commit_message=head["message"],
            commit_author=head["author"],
            commit_url=head["url"],
        )
        record(
            "environment.branch_merged" if strategy == "merge" else "environment.branch_rebased",
            target,
            actor=request.user,
            source_branch=source.branch,
            target_branch=target.branch,
            strategy=strategy,
            github_sha=result.get("sha") or head["sha"],
            deployment_id=str(deployment.id),
        )
        return Response({"merged": True, "strategy": strategy, "target_environment_id": str(target.id), "deployment_id": str(deployment.id)})


class BackupAccessView(APIView):
    """GET /environments/backup-access/{project_id}/ -- is the Backups tab open to me, and what happened to my requests.
    POST the same URL with {message} -- ask the platform team for access (they are emailed)."""

    permission_classes = [permissions.IsAuthenticated]

    def _project(self, request, project_id):
        from projects.models import Project

        return get_object_or_404(Project.objects.for_user(request.user), pk=project_id)

    def get(self, request, project_id):
        from environments import backup_access
        from environments.models import BackupAccessRequest

        project = self._project(request, project_id)
        reqs = BackupAccessRequest.objects.filter(project=project, requested_by=request.user)[:10]
        return Response({
            "level": backup_access.level(request.user, project),
            "requests": [{"id": str(r.id), "message": r.message, "status": r.status, "status_label": r.get_status_display(),
                          "reply": r.reply, "created_at": r.created_at.isoformat()} for r in reqs],
        })

    def post(self, request, project_id):
        from branding.alerts import alert_operator
        from environments import backup_access
        from environments.models import BackupAccessRequest

        project = self._project(request, project_id)
        if backup_access.level(request.user, project) == "all":
            return Response({"error": {"code": "already_open", "message": "Backups are already open to you."}}, status=409)
        message = str(request.data.get("message") or "").strip()
        if len(message) < 10:
            return Response({"error": {"code": "message_too_short", "message": "Tell us what you need and why (at least a sentence)."}}, status=400)
        if BackupAccessRequest.objects.filter(project=project, requested_by=request.user, status="pending").exists():
            return Response({"error": {"code": "already_waiting", "message": "You already have a request waiting. We will answer it here and by email."}}, status=409)
        req = BackupAccessRequest.objects.create(project=project, requested_by=request.user, message=message[:2000])
        record("backup.access_requested", req, actor=request.user)
        alert_operator(f"Backup access requested: {project.name}", f"{request.user.email} asks for access to the backups of {project.name}.\n\n{message[:600]}\n\nAnswer it in the admin: Backup access requests.")
        return Response({"id": str(req.id), "status": req.status}, status=201)

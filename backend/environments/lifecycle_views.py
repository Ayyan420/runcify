"""POST /environments/<id>/sleep/ and /wake/ -- stop or start a staging/development environment by hand."""

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from deployment_engine.adapter import get_engine
from deployment_engine.locks import EnvironmentLocked
from environments import long_ops
from environments.models import Environment
from projects.roles import ADMIN_ROLES
from environments.views import _can_operate, _deny, _project_role, _subscription_locked, _subscription_locked_response


class _Base(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def load(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id)
        if not _can_operate(request.user, env):
            return env, _deny("You cannot change this environment.")
        if _subscription_locked(env.project):
            return env, _subscription_locked_response()
        return env, None


class EnvironmentSleepView(_Base):
    def post(self, request, environment_id):
        env, denied = self.load(request, environment_id)
        if denied:
            return denied
        if env.kind == "production":
            return Response({"error": {"code": "production_never_sleeps", "message": "Production cannot be put to sleep."}}, status=409)
        if env.status != "running":
            return Response({"error": {"code": "not_running", "message": f"This environment is {env.status}."}}, status=409)
        get_engine().stop(env)
        Environment.objects.filter(pk=env.pk).update(status="sleeping")
        record("environment.slept", env, actor=request.user, reason="manual")
        return Response({"status": "sleeping"})


class EnvironmentWakeView(_Base):
    def post(self, request, environment_id):
        env, denied = self.load(request, environment_id)
        if denied:
            return denied
        if env.status != "sleeping":
            return Response({"error": {"code": "not_sleeping", "message": f"This environment is {env.status}, not asleep."}}, status=409)
        from environments.waker import wake

        wake(env, actor=request.user)
        return Response({"status": "running"})


class EnvironmentRestartView(_Base):
    """Start the app again without building, with the variables and domains it has now. For a stuck app, or after changing a variable."""

    def post(self, request, environment_id):
        env, denied = self.load(request, environment_id)
        if denied:
            return denied
        if env.status != "running":
            return Response({"error": {"code": "not_running", "message": f"This environment is {env.status}. Only a running one can be restarted."}}, status=409)
        try:
            long_ops.run("release", env, request.user)
        except long_ops.StillWorking:
            return Response({"status": "running", "started": True}, status=202)
        except EnvironmentLocked:
            return Response({"error": {"code": "environment_locked", "message": "A deployment is in progress. It restarts the app by itself."}}, status=409)
        except Exception as exc:  # noqa: BLE001
            record("environment.restart_failed", env, actor=request.user, error=str(exc)[:300])
            return Response({"error": {"code": "restart_failed", "message": f"It could not be restarted: {str(exc)[:500]}"}}, status=502)
        record("environment.restarted", env, actor=request.user)
        return Response({"status": "running"})


class EnvironmentBuildLogView(_Base):
    """GET /environments/<id>/build-log/?offset=N -- lines of the current or latest deploy since `offset`."""

    def get(self, request, environment_id):
        from environments import buildlog

        env = get_object_or_404(Environment.objects.for_user(request.user), pk=environment_id)
        try:
            offset = int(request.query_params.get("offset", 0))
        except ValueError:
            offset = 0
        return Response(buildlog.read(env.id, offset))


class EnvironmentKeepAwakeView(_Base):
    """POST {value: true|false}: never put this staging or development to sleep (or allow it again). Production never sleeps anyway."""

    def post(self, request, environment_id):
        env, denied = self.load(request, environment_id)
        if denied:
            return denied
        if env.kind == "production":
            return Response({"error": {"code": "production_never_sleeps", "message": "Production never goes to sleep."}}, status=409)
        env.keep_awake = bool(request.data.get("value"))
        env.save(update_fields=["keep_awake"])
        record("environment.keep_awake", env, actor=request.user, value=env.keep_awake)
        return Response({"keep_awake": env.keep_awake})


class EnvironmentOutgoingMailView(_Base):
    """POST {value: true|false}: let this staging or development send real e-mail and run scheduled jobs. Off by default: its data is a copy of real customers."""

    def post(self, request, environment_id):
        env, denied = self.load(request, environment_id)
        if denied:
            return denied
        if _project_role(request.user, env.project) not in ADMIN_ROLES and not request.user.is_superuser:
            return _deny("Only an owner or admin can let a copy send real e-mail.")
        if env.kind == "production":
            return Response({"error": {"code": "production_always_may", "message": "Production can always send e-mail."}}, status=409)
        env.allow_outgoing_mail = bool(request.data.get("value"))
        env.save(update_fields=["allow_outgoing_mail"])
        record("environment.outgoing_mail", env, actor=request.user, value=env.allow_outgoing_mail)
        return Response({"allow_outgoing_mail": env.allow_outgoing_mail, "message": "Saved. Redeploy it to apply."})


class EnvironmentBranchView(_Base):
    """POST {branch}: point a staging or development environment at another branch that exists on GitHub. Redeploy to build it."""

    def post(self, request, environment_id):
        import re

        from github_integration.client import GitHubIntegrationError, branch_head

        env, denied = self.load(request, environment_id)
        if denied:
            return denied
        if env.kind == "production":
            return Response({"error": {"code": "production_branch", "message": "Production follows the project's production branch."}}, status=409)
        branch = str(request.data.get("branch", "")).strip()
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,98}$", branch) or ".." in branch:
            return Response({"error": {"code": "bad_branch", "message": "That is not a valid branch name."}}, status=400)
        if Environment.objects.filter(project=env.project, branch=branch).exclude(pk=env.pk).exists():
            return Response({"error": {"code": "branch_in_use", "message": "Another environment already uses that branch."}}, status=409)
        gh = getattr(env.project, "github_installation", None)
        if gh and not gh.installation_id.startswith("manual-"):
            try:
                branch_head(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, branch=branch)
            except GitHubIntegrationError:
                return Response({"error": {"code": "no_such_branch", "message": "That branch does not exist on GitHub yet."}}, status=404)
        old, env.branch = env.branch, branch
        env.save(update_fields=["branch"])
        record("environment.branch_changed", env, actor=request.user, old=old, new=branch)
        return Response({"branch": branch, "message": "Saved. Redeploy to build the new branch."})


class EnvironmentDomainVerifyView(_Base):
    """POST: really check that the custom domain's DNS points at this platform."""

    def post(self, request, environment_id, domain_id):
        from environments import dnscheck
        from environments.models import Domain
        from environments.serializers import DomainSerializer

        env = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__workspace", "server"), pk=environment_id)
        if _project_role(request.user, env.project) not in ADMIN_ROLES:
            return _deny("Only owners/admins can check domains.")
        domain = get_object_or_404(Domain, pk=domain_id, environment=env)
        default = env.domains.filter(kind="default_subdomain").first()
        was_ok = domain.dns_ok
        ok, message = dnscheck.check(domain.hostname, default.hostname if default else "", env.server.hostname_or_ip if env.server_id else "")
        domain.dns_ok, domain.dns_message, domain.dns_checked_at = ok, message, timezone.now()
        domain.save(update_fields=["dns_ok", "dns_message", "dns_checked_at"])
        if ok != was_ok:
            long_ops.routes_changed(env)
        return Response(DomainSerializer(domain).data)


class EnvironmentDnsInfoView(_Base):
    """GET: what to put at the DNS provider for this environment: the free address (CNAME target) and the server's address (A record)."""

    def get(self, request, environment_id):
        import ipaddress
        import socket

        env = get_object_or_404(Environment.objects.for_user(request.user).select_related("server"), pk=environment_id)
        default = env.domains.filter(kind="default_subdomain").first()
        ip = ""
        if env.server_id:
            host = env.server.hostname_or_ip
            try:
                ipaddress.ip_address(host)
                ip = host
            except ValueError:
                try:
                    ip = socket.gethostbyname(host)
                except OSError:
                    ip = ""
        return Response({"target": default.hostname if default else "", "server_ip": ip})

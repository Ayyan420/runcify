"""Project settings that change what a project runs on or where it lives: runtime version, public address, GitHub connection status."""
import re

from django.utils import timezone
from rest_framework import generics, permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from branding.models import StackConfig
from environments.models import Domain, Environment
from projects.models import Project
from projects.views import _can_manage_team

LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,40}[a-z0-9])$")
RESERVED = {"www", "admin", "api", "mail", "smtp", "ftp", "ns1", "ns2", "app", "apps", "console", "dashboard", "status", "support", "billing", "root", "traefik"}


def _project(request, project_id):
    return generics.get_object_or_404(Project.objects.alive().for_user(request.user), id=project_id)


def _err(code, message, status=400):
    return Response({"error": {"code": code, "message": message}}, status=status)


class ProjectVersionView(APIView):
    """GET the versions this project's stack offers; PATCH {stack_version} to change it (applies at the next deploy).
    Odoo: a different major version needs a database migration, so it is only allowed before the first deploy. Support does the rest."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, project_id):
        project = _project(request, project_id)
        cfg = StackConfig.objects.filter(stack=project.stack).first()
        return Response({"stack": project.stack, "version": project.stack_version, "options": list(cfg.versions) if cfg else [], "locked": self._locked(project)})

    @staticmethod
    def _locked(project) -> str:
        if project.stack == "odoo" and project.environments.filter(deployments__isnull=False).exists():
            return "An Odoo database can not simply change major version. Ask support to migrate it, or create a new project and restore a backup into it."
        return ""

    def patch(self, request, project_id):
        project = _project(request, project_id)
        if not _can_manage_team(request.user, project):
            return _err("forbidden", "Only project owners/admins can change this.", 403)
        if self._locked(project):
            return _err("locked", self._locked(project), 409)
        cfg = StackConfig.objects.filter(stack=project.stack).first()
        version = str(request.data.get("stack_version", "")).strip()
        if not version or (cfg and cfg.versions and version not in cfg.versions):
            return _err("bad_version", "Choose one of the versions offered for this stack.")
        old, project.stack_version = project.stack_version, version
        project.save(update_fields=["stack_version"])
        record("project.version_changed", project, actor=request.user)
        return Response({"stack": project.stack, "version": version, "previous": old, "message": "Saved. It applies from the next deploy."})


class ProjectAddressView(APIView):
    """POST {environment_id, label} renames the platform-generated address (label.<platform domain>). The proxy is updated right away, without a build."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, project_id):
        project = _project(request, project_id)
        if not _can_manage_team(request.user, project):
            return _err("forbidden", "Only project owners/admins can change this.", 403)
        env = generics.get_object_or_404(Environment, id=request.data.get("environment_id"), project=project)
        label = str(request.data.get("label", "")).strip().lower()
        if not LABEL.match(label) or label in RESERVED or "--" in label:
            return _err("bad_label", "Use 3 to 42 letters, numbers or single dashes. Reserved names like www or admin are not allowed.")
        domain = env.domains.filter(kind="default_subdomain").first()
        if not domain or "." not in domain.hostname:
            return _err("no_default", "This environment has no platform address to rename.")
        base = domain.hostname.split(".", 1)[1]
        new = f"{label}.{base}"
        if new == domain.hostname:
            return Response({"hostname": new, "message": "That is already the address."})
        if Domain.objects.filter(hostname=new).exists():
            return _err("taken", "That address is taken. Try another.", 409)
        old, domain.hostname, domain.ssl_status = domain.hostname, new, "pending"
        domain.save(update_fields=["hostname", "ssl_status"])
        try:
            from infrastructure import dns

            dns.release_environment(env.id)
            dns.sync_environment(env)
        except Exception:  # noqa: BLE001  (DNS trouble is reported by the DNS module itself)
            pass
        from environments import long_ops

        long_ops.routes_changed(env)
        record("environment.address_changed", project, actor=request.user)
        return Response({"hostname": new, "previous": old, "message": "Saved. The new address starts working in a moment; the old one stops."})


class ProjectGithubStatusView(APIView):
    """GET how the GitHub connection is doing: installation, repository access now, and when GitHub last pushed us an event."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, project_id):
        project = _project(request, project_id)
        gh = getattr(project, "github_installation", None)
        if not gh:
            return Response({"connected": False})
        out = {"connected": True, "repo": gh.repo_full_name, "branch": gh.default_branch, "source": gh.repo_source, "last_webhook_at": gh.last_webhook_at,
               "manual": gh.installation_id.startswith("manual-"), "access": "unknown", "detail": ""}
        if not out["manual"]:
            try:
                from github_integration.client import branch_head

                head = branch_head(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, branch=gh.default_branch)
                out.update(access="ok", detail=f"Latest commit on {gh.default_branch}: {head['message'][:80]}")
            except Exception as exc:  # noqa: BLE001
                out.update(access="failed", detail=str(exc)[:200] or "GitHub did not answer.")
        out["checked_at"] = timezone.now()
        return Response(out)


class CustomRoleView(APIView):
    """GET /projects/roles/ -- the named roles of the workspaces you own (and of the ones you belong to, to show names).
    POST {name, base_role, production_access, description} creates one in your own workspace."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from projects.models import CustomRole

        rows = CustomRole.objects.filter(workspace__owner=request.user) | CustomRole.objects.filter(members__user=request.user)
        return Response([self.dump(r) for r in rows.distinct()])

    @staticmethod
    def dump(r):
        return {"id": str(r.id), "name": r.name, "base_role": r.base_role, "production_access": r.production_access, "description": r.description, "members": r.members.count()}

    def post(self, request):
        from projects.models import CustomRole

        ws = request.user.owned_workspaces.first()
        if not ws:
            return _err("no_workspace", "You need to own a workspace to create roles.")
        name = str(request.data.get("name", "")).strip()
        base = str(request.data.get("base_role", "developer"))
        if not 2 <= len(name) <= 40:
            return _err("bad_name", "Give the role a name of 2 to 40 characters.")
        if base not in dict(CustomRole.BASE_CHOICES):
            return _err("bad_base", "Pick Admin, Developer, Tester or Billing viewer as the base.")
        if CustomRole.objects.filter(workspace=ws, name__iexact=name).exists():
            return _err("exists", "You already have a role with that name.", 409)
        role = CustomRole.objects.create(workspace=ws, name=name, base_role=base, production_access=bool(request.data.get("production_access", True)), description=str(request.data.get("description", ""))[:200])
        record("workspace.role_created", ws, actor=request.user)
        return Response(self.dump(role), status=201)


class CustomRoleDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def _role(self, request, role_id):
        from projects.models import CustomRole

        return generics.get_object_or_404(CustomRole, id=role_id, workspace__owner=request.user)

    def patch(self, request, role_id):
        role = self._role(request, role_id)
        if "production_access" in request.data:
            role.production_access = bool(request.data["production_access"])
        if "description" in request.data:
            role.description = str(request.data["description"])[:200]
        role.save()
        return Response(CustomRoleView.dump(role))

    def delete(self, request, role_id):
        role = self._role(request, role_id)
        role.delete()  # members keep their built-in role
        return Response(status=204)


class ProjectStagingPrefixView(APIView):
    """GET the word and an example address; POST {prefix} to change it (owner or admin). Blank means "staging".
    Staging environments that exist get their new free address at once; the old address stops working."""

    permission_classes = [permissions.IsAuthenticated]

    def _example(self, project, word):
        from branding.domains import default_environment_domain

        from projects import addresses

        old = project.staging_prefix
        project.staging_prefix = word
        try:
            return f"{addresses.label_for(project, 'staging')}.{default_environment_domain()}"
        finally:
            project.staging_prefix = old

    def get(self, request, project_id):
        from projects import addresses

        project = _project(request, project_id)
        return Response({"prefix": project.staging_prefix, "effective": addresses.prefix_of(project), "example": self._example(project, project.staging_prefix)})

    def post(self, request, project_id):
        from django.core.exceptions import ValidationError

        from projects import addresses

        project = _project(request, project_id)
        if not _can_manage_team(request.user, project):
            return _err("forbidden", "Only project owners/admins can change this.", 403)
        word = str(request.data.get("prefix", "")).strip().lower()
        try:
            addresses.validate_staging_prefix(word)
        except ValidationError as exc:
            return _err("bad_prefix", " ".join(exc.messages))
        project.staging_prefix = word
        project.save(update_fields=["staging_prefix"])
        changed = addresses.apply_staging_prefix(project)
        record("project.staging_prefix_changed", project, actor=request.user, prefix=word or "staging")
        return Response({
            "prefix": word, "effective": word or "staging", "example": self._example(project, word),
            "changed": [{"branch": b, "old": o, "new": n} for b, o, n in changed],
            "message": (f'Staging addresses now use "{word or "staging"}". ' + ("Redeploy staging to serve the new address; the old one stops working." if changed else "No staging environment needed a new address yet.")),
        })


class StagingAccessView(APIView):
    """GET / POST {restrict, user_ids}: who may change staging and development environments. Owner only. Production is not covered."""

    permission_classes = [permissions.IsAuthenticated]

    def _data(self, project):
        from projects.models import StagingAccess

        allowed = set(StagingAccess.objects.filter(project=project).values_list("user_id", flat=True))
        return {"restrict": project.restrict_staging,
                "members": [{"user_id": str(m.user_id), "email": m.user.email, "role": m.role, "allowed": m.user_id in allowed} for m in project.members.select_related("user").exclude(role="owner")]}

    def get(self, request, project_id):
        return Response(self._data(_project(request, project_id)))

    def post(self, request, project_id):
        from projects.models import StagingAccess
        from projects.views import _is_project_owner

        project = _project(request, project_id)
        if not _is_project_owner(request.user, project):
            return _err("forbidden", "Only the project owner can limit who changes staging.", 403)
        ids = {str(i) for i in (request.data.get("user_ids") or [])}
        valid = {str(m.user_id) for m in project.members.all()}
        project.restrict_staging = bool(request.data.get("restrict"))
        project.save(update_fields=["restrict_staging"])
        StagingAccess.objects.filter(project=project).exclude(user_id__in=ids & valid).delete()
        for uid in ids & valid:
            StagingAccess.objects.get_or_create(project=project, user_id=uid)
        record("project.staging_access_changed", project, actor=request.user, restrict=project.restrict_staging, people=len(ids & valid))
        return Response(self._data(project))


class GithubCollaboratorsView(APIView):
    """The repository's own collaborators on GitHub: SEPARATE from the platform team. GET list, POST {username, permission}, DELETE <username>/."""

    permission_classes = [permissions.IsAuthenticated]

    def _gh(self, project):
        gh = getattr(project, "github_installation", None)
        if not gh or gh.installation_id.startswith("manual-"):
            return None
        return gh

    def get(self, request, project_id):
        from github_integration.client import GitHubIntegrationError, list_collaborators
        project = _project(request, project_id)
        gh = self._gh(project)
        if not gh:
            return Response({"connected": False, "results": [], "error": ""})
        try:
            return Response({"connected": True, "repo": gh.repo_full_name, "results": list_collaborators(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name), "error": ""})
        except GitHubIntegrationError as exc:
            return Response({"connected": True, "repo": gh.repo_full_name, "results": [], "error": str(exc)})

    def post(self, request, project_id):
        from github_integration.client import GitHubIntegrationError, add_collaborator, valid_username

        project = _project(request, project_id)
        if not _can_manage_team(request.user, project):
            return _err("forbidden", "Only project owners, managers and admins can change this.", 403)
        gh = self._gh(project)
        username = str(request.data.get("username", "")).strip().lstrip("@")
        if not gh:
            return _err("no_github", "Connect a GitHub repository first.", 409)
        if not valid_username(username):
            return _err("bad_username", "That is not a valid GitHub username.")
        try:
            state = add_collaborator(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, username=username, permission="push" if request.data.get("permission") == "push" else "pull")
        except GitHubIntegrationError as exc:
            return _err("github_refused", str(exc), 502)
        record("project.github_collaborator_added", project, actor=request.user, username=username)
        return Response({"username": username, "state": state})

    def delete(self, request, project_id, username):
        from github_integration.client import GitHubIntegrationError, remove_collaborator

        project = _project(request, project_id)
        if not _can_manage_team(request.user, project):
            return _err("forbidden", "Only project owners, managers and admins can change this.", 403)
        gh = self._gh(project)
        if not gh:
            return _err("no_github", "Connect a GitHub repository first.", 409)
        try:
            remove_collaborator(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name, username=username)
        except GitHubIntegrationError as exc:
            return _err("github_refused", str(exc), 502)
        record("project.github_collaborator_removed", project, actor=request.user, username=username)
        return Response(status=204)


class GithubUserSearchView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, project_id):
        from github_integration.client import search_users

        project = _project(request, project_id)
        gh = getattr(project, "github_installation", None)
        q = str(request.query_params.get("q", "")).strip()
        if not gh or gh.installation_id.startswith("manual-") or len(q) < 2:
            return Response({"results": []})
        return Response({"results": search_users(installation_id=gh.installation_id, query=q)})


class RevisionView(APIView):
    """GET which exact image and commit run, and whether rebuilds are pinned. POST {pinned} to pin or follow the newest patched base image."""

    permission_classes = [permissions.IsAuthenticated]

    def _data(self, project):
        from environments.models import Deployment

        prod = project.environments.filter(kind="production").first()
        last = Deployment.objects.filter(environment=prod, status="succeeded").order_by("-created_at").first() if prod else None
        return {"pinned": project.pin_base_image, "image": last.image_ref if last else "", "commit": last.git_commit_sha[:7] if last else "", "message": last.commit_message if last else "", "deployed": last.created_at if last else None}

    def get(self, request, project_id):
        return Response(self._data(_project(request, project_id)))

    def post(self, request, project_id):
        project = _project(request, project_id)
        if not _can_manage_team(request.user, project):
            return _err("forbidden", "Only project owners, managers and admins can change this.", 403)
        project.pin_base_image = bool(request.data.get("pinned"))
        project.save(update_fields=["pin_base_image"])
        record("project.base_image_pinned" if project.pin_base_image else "project.base_image_unpinned", project, actor=request.user)
        return Response(self._data(project))


class FeaturesView(APIView):
    """GET /projects/<id>/features/ -- what is switched on for this project, from its stack, plan and the asker's role. Anything off says why."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, project_id):
        from branding.models import StackConfig
        from environments.models import Environment
        from projects.roles import ADMIN_ROLES, WRITE_ROLES

        project = _project(request, project_id)
        sub = getattr(project, "subscription", None)
        plan = sub.plan if sub else None
        gh = getattr(project, "github_installation", None)
        role = "owner" if (request.user.is_superuser or project.workspace.owner_id == request.user.id) else (project.members.filter(user=request.user).values_list("role", flat=True).first() or "")
        is_odoo, is_dockerfile = project.stack == "odoo", project.stack == "dockerfile"
        used = Environment.objects.filter(project=project).exclude(kind="production").exclude(status__in=["deleting"]).count()
        included = (plan.included_staging_count if plan else 0) + (sub.extra_staging_count if sub else 0)
        cfg = StackConfig.objects.filter(stack=project.stack).first()
        versions = [v for v in (cfg.versions if cfg else []) if v != project.stack_version]

        def row(group, title, text, enabled=True, why=""):
            return {"group": group, "title": title, "text": text, "enabled": enabled, "why": why}

        rows = [
            row("Deploy", "Deploy from the dashboard", "Pick any environment and press Redeploy.", role in WRITE_ROLES, "Your role cannot deploy." if role not in WRITE_ROLES else ""),
            row("Deploy", "Deploy on every git push", "GitHub is connected and a push to an environment's branch deploys it." + (f" Last push seen {gh.last_webhook_at:%Y-%m-%d %H:%M} UTC." if gh and gh.last_webhook_at else ""), bool(gh and not gh.installation_id.startswith("manual-")), "Connect a GitHub repository with the App."),
            row("Deploy", "Build and start commands", "Odoo is built from the official image plus your addons: nothing to configure." if is_odoo else "Set install, build and start commands, or use a framework preset.", not is_odoo, "Not for Odoo." if is_odoo else ""),
            row("Deploy", "Your own Dockerfile", "Choose its path and build context.", is_dockerfile, "Only for the Dockerfile stack."),
            row("Deploy", "Update Odoo modules on deploy", "Choose changed modules only, a list, or none in the project settings.", is_odoo, "Only for Odoo."),
            row("Deploy", "Stack version", "Change it in Settings; it applies from the next deploy." if not is_odoo else "Odoo major versions need a migration request.", bool(versions) and not is_odoo, "Odoo needs a migration request." if is_odoo else "No other version is offered."),
            row("Environments", "Staging and development environments", f"You use {used} of {included} included." if included else "This plan includes none.", used < included, "You are using all that your plan includes. Change the plan to add more." if used >= included else ""),
            row("Environments", "Merge between environments (drag and drop)", "Drag one environment onto another: its branch is merged on GitHub. Into production: owner, manager or admin.", role in WRITE_ROLES, "Your role cannot merge."),
            row("Environments", "Keep a staging awake", "Stop it from sleeping when idle.", role in WRITE_ROLES, "Your role cannot change environments."),
            row("Data", "Copy production data into staging", "Takes a fresh backup, restores it into staging and switches off emails and scheduled jobs on the copy.", role in ADMIN_ROLES, "Owners, managers and admins only."),
            row("Data", "Backups and restore", "Automatic backups of production plus manual ones, encrypted; restore any of them to staging.", True),
            row("Data", "Restore to production", "A one-time code is emailed to the workspace owner and a phrase is typed.", role == "owner", "Only the owner."),
            row("Data", "Import an existing database", "Upload a .sql, .gz or an Odoo backup .zip. Production needs the owner's emailed code.", role in ADMIN_ROLES, "Owners, managers and admins only."),
            row("Access", "Terminal in the container", "A restricted shell as the app user.", role in WRITE_ROLES, "Your role has no terminal."),
            row("Access", "Custom domains and automatic HTTPS", "Point a CNAME at your project and press Verify DNS.", role in ADMIN_ROLES, "Owners, managers and admins only."),
            row("Access", "Environment variables and secrets", "Secrets are write-only after saving.", role in WRITE_ROLES, "Your role cannot change them."),
            row("Access", "Team members and roles", "Invite people as Manager, Admin, Developer, Tester, Billing or Viewer.", role in ADMIN_ROLES, "Owners, managers and admins only."),
            row("Observe", "Live logs", "Real output of your running app.", True),
            row("Observe", "CPU and memory metrics and uptime alerts", "Live from the container.", True),
        ]
        return Response({"stack": project.stack, "plan": plan.name if plan else "", "role": role, "results": rows})


class NotificationWebhooksView(APIView):
    """GET list, POST {kind, url, label}, PATCH/DELETE <id>/: Slack, Discord or JSON addresses that also get this project's notifications. Owner, manager, admin."""

    permission_classes = [permissions.IsAuthenticated]

    @staticmethod
    def _row(h):
        # The address itself is a secret and is never sent back, only a hint of where it points.
        from urllib.parse import urlparse

        return {"id": str(h.id), "kind": h.kind, "label": h.label, "enabled": h.enabled,
                "host": urlparse(h.url).hostname or "", "last_status": h.last_status,
                "last_sent_at": h.last_sent_at.isoformat() if h.last_sent_at else None}

    def _allowed(self, request, project):
        return _can_manage_team(request.user, project)

    def get(self, request, project_id):
        project = _project(request, project_id)
        return Response({"webhooks": [self._row(h) for h in project.webhooks.order_by("created_at")]})

    def post(self, request, project_id):
        from notifications.utils import _is_public_url

        project = _project(request, project_id)
        if not self._allowed(request, project):
            return _err("forbidden", "Only an owner, manager or admin can add a webhook.", 403)
        kind = request.data.get("kind", "generic")
        url = str(request.data.get("url") or "").strip()
        if kind not in ("slack", "discord", "generic"):
            return _err("invalid_kind", "Kind must be slack, discord or generic.")
        if not _is_public_url(url):
            return _err("invalid_url", "Use a public https address.")
        if project.webhooks.count() >= 5:
            return _err("too_many", "A project can have up to 5 webhooks.")
        h = project.webhooks.create(kind=kind, url=url, label=str(request.data.get("label") or "")[:80])
        record("project.webhook_added", project, actor=request.user, kind=kind)
        return Response(self._row(h), status=201)

    def patch(self, request, project_id, webhook_id):
        project = _project(request, project_id)
        if not self._allowed(request, project):
            return _err("forbidden", "Only an owner, manager or admin can change a webhook.", 403)
        h = generics.get_object_or_404(project.webhooks, id=webhook_id)
        if "enabled" in request.data:
            h.enabled = bool(request.data["enabled"])
        if "label" in request.data:
            h.label = str(request.data["label"])[:80]
        h.save(update_fields=["enabled", "label"])
        return Response(self._row(h))

    def delete(self, request, project_id, webhook_id):
        project = _project(request, project_id)
        if not self._allowed(request, project):
            return _err("forbidden", "Only an owner, manager or admin can remove a webhook.", 403)
        generics.get_object_or_404(project.webhooks, id=webhook_id).delete()
        record("project.webhook_removed", project, actor=request.user)
        return Response(status=204)


class NotificationWebhookTestView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, project_id, webhook_id):
        from notifications.models import Notification
        from notifications.utils import send_webhooks

        project = _project(request, project_id)
        if not _can_manage_team(request.user, project):
            return _err("forbidden", "Only an owner, manager or admin can test a webhook.", 403)
        h = generics.get_object_or_404(project.webhooks, id=webhook_id)
        # Not saved: a test must not show up in the project's notification bell.
        n = Notification(project=project, kind="operator_message", severity="info",
                         title="Test message from Runcify", message="If you can read this, the webhook works.")
        send_webhooks(None, only=h, notification=n)
        h.refresh_from_db()
        return Response(NotificationWebhooksView._row(h))


class ProjectBranchesView(APIView):
    """GET: the branch names of the project's GitHub repository, to pick from. Empty (not an error) when GitHub is not connected."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, project_id):
        from github_integration.client import GitHubIntegrationError, list_branches

        project = _project(request, project_id)
        gh = getattr(project, "github_installation", None)
        if not gh or gh.installation_id.startswith("manual-"):
            return Response({"branches": [], "connected": False})
        try:
            return Response({"branches": list_branches(installation_id=gh.installation_id, repo_full_name=gh.repo_full_name), "connected": True})
        except GitHubIntegrationError as exc:
            return Response({"branches": [], "connected": True, "error": str(exc)})


class ProjectRegionView(APIView):
    """GET: where the project runs, and the regions it could move to. POST {region}: moves every environment there (Owner only).
    Each environment is offline while its data is copied; the old copy stays until the new one works."""

    permission_classes = [permissions.IsAuthenticated]

    def _plan(self, project):
        return getattr(getattr(project, "subscription", None), "plan", None)

    def get(self, request, project_id):
        from deployment_engine.placement import NoCapacityAvailable, select_server_for_environment
        from environments.views import _project_region
        from infrastructure.models import DeploymentRegion

        project = _project(request, project_id)
        plan, now = self._plan(project), _project_region(project) or ""
        dedicated = bool(plan and plan.requires_dedicated_server)
        out = []
        for region in DeploymentRegion.objects.filter(is_active=True):
            room = region.code == now
            if plan and not room and not dedicated:
                try:
                    select_server_for_environment(project.workspace, plan, "production", region.code)
                    room = True
                except NoCapacityAvailable:
                    pass
            out.append({"code": region.code, "label": region.label, "available": room, "current": region.code == now})
        return Response({"region": now, "regions": out, "dedicated": dedicated})

    def post(self, request, project_id):
        from deployment_engine.placement import NoCapacityAvailable, select_server_for_environment
        from environments import long_ops
        from environments.views import _project_region, _subscription_locked, _subscription_locked_response
        from infrastructure.models import DeploymentRegion
        from projects.views import _is_project_owner

        project = _project(request, project_id)
        if not _is_project_owner(request.user, project):
            return _err("forbidden", "Only the project owner can move it to another region.", 403)
        if _subscription_locked(project):
            return _subscription_locked_response()
        code, plan = str(request.data.get("region", "")), self._plan(project)
        if not DeploymentRegion.objects.filter(code=code, is_active=True).exists():
            return _err("unknown_region", "Choose one of the listed regions.")
        if code == _project_region(project):
            return _err("same_region", "The project already runs there.")
        if not plan:
            return _err("no_plan", "This project has no plan yet.", 409)
        if plan.requires_dedicated_server:
            return _err("dedicated", "This project runs on your own dedicated server. Contact support to move it.", 409)
        environments = list(project.environments.exclude(status="deleting").select_related("server"))
        if any(e.status in ("provisioning", "migrating") for e in environments):
            return _err("busy", "A deployment is in progress. Try again when it has finished.", 409)
        try:
            servers = {e.pk: select_server_for_environment(project.workspace, plan, "production" if e.kind == "production" else "staging", code) for e in environments}
        except NoCapacityAvailable:
            return _err("no_capacity", "That region has no room for this project right now. We can add more: contact support.", 409)
        record("project.region_change_started", project, actor=request.user, region=code)
        for e in sorted(environments, key=lambda e: e.kind == "production"):  # tests first: if it does not work there, production has not moved yet
            long_ops.start("move", e, request.user, server_id=str(servers[e.pk].pk))
        return Response({"started": True, "message": "The move has started. Each environment is offline for a few minutes while its data is copied."}, status=202)

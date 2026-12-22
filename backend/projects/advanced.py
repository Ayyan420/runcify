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
    """POST {environment_id, label} renames the platform-generated address (label.<platform domain>). Needs a redeploy to take effect."""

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
        record("environment.address_changed", project, actor=request.user)
        return Response({"hostname": new, "previous": old, "message": "Saved. Redeploy to start serving the new address; the old one stops working."})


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

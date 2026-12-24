from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from projects.roles import ADMIN_ROLES
from branding.email_delivery import send_platform_email
from branding.models import BrandConfig
from infrastructure import dedicated
from projects.models import Project, ProjectInvitation, ProjectMember
from projects.serializers import (
    ProjectCreateSerializer,
    ProjectInvitationCreateSerializer,
    ProjectInvitationSerializer,
    ProjectListSerializer,
    ProjectMemberSerializer,
    ProjectRuntimeConfigSerializer,
)
from workspaces.models import Workspace


class ProjectListCreateView(generics.ListCreateAPIView):
    """
    docs/dev/04-api-reference.md: GET/POST /projects/. Scoped to the
    requesting user's workspace(s) -- see the multi-tenant query rule in
    docs/dev/03-data-model.md.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Project.objects.alive().for_user(self.request.user).select_related(
            "subscription", "subscription__plan", "runtime_config", "github_installation"
        )

    def get_serializer_class(self):
        return ProjectCreateSerializer if self.request.method == "POST" else ProjectListSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if self.request.method == "POST":
            user = self.request.user
            # Accounts made outside signup (createsuperuser, setup_runcify) have no workspace yet.
            workspace = user.owned_workspaces.first() or Workspace.objects.create(name=f"{user.email}'s workspace", owner=user)
            context["workspace"] = workspace
            from branding.domains import default_environment_domain

            context["default_environment_domain"] = default_environment_domain()
        return context

    def create(self, request, *args, **kwargs):
        # ProjectCreateSerializer's input fields (plan_id, installation_id,
        # staging_branch, ...) don't map onto Project's own attributes, so
        # the response must be re-serialized with the read-side serializer
        # rather than reusing the input serializer's .data.
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = serializer.save()
        record("project.created", project, actor=request.user)
        output = ProjectListSerializer(project, context=self.get_serializer_context())
        headers = self.get_success_headers(output.data)
        return Response(output.data, status=status.HTTP_201_CREATED, headers=headers)


DELETE_OTP_PURPOSE = "project_delete"


def _is_project_owner(user, project) -> bool:
    if user.is_superuser or project.workspace.owner_id == user.pk:
        return True
    return ProjectMember.objects.filter(project=project, user=user, role="owner").exists()


class ProjectDeleteRequestView(APIView):
    """POST /projects/<id>/delete-request/ -- emails a 10-minute code to the workspace owner."""

    permission_classes = [permissions.IsAuthenticated]
    throttle_scope = "auth"

    def post(self, request, project_id):
        from core.otp import generate_otp

        project = generics.get_object_or_404(Project.objects.alive().for_user(request.user).select_related("workspace__owner"), id=project_id)
        if not _is_project_owner(request.user, project):
            return Response({"error": {"code": "forbidden", "message": "Only the project owner can delete it."}}, status=403)
        owner = project.workspace.owner
        brand = BrandConfig.objects.first()
        product = brand.product_name if brand else "Runcify"
        code = generate_otp(DELETE_OTP_PURPOSE, str(project.id))
        send_platform_email(
            owner.email, f"Confirm deleting {project.name} on {product}",
            f"{request.user.email} asked to permanently delete the project '{project.name}', its environments and its data.\n\n"
            f"Confirmation code: {code}\n\nIt expires in 10 minutes. If this was not you, ignore this email and change your password.",
        )
        record("project.delete_requested", project, actor=request.user)
        return Response({"sent": True})


class ProjectLeaveView(APIView):
    """POST /projects/<id>/leave/ -- a team member removes themselves. The owner cannot leave."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, project_id):
        project = generics.get_object_or_404(Project.objects.alive().for_user(request.user).select_related("workspace"), id=project_id)
        if project.workspace.owner_id == request.user.pk or ProjectMember.objects.filter(project=project, user=request.user, role="owner").exists():
            return Response({"error": {"code": "owner_cannot_leave", "message": "The owner cannot leave. Delete the project instead."}}, status=409)
        if str(request.data.get("confirm", "")).lower() != "yes":
            return Response({"error": {"code": "confirm_required", "message": "Type yes to confirm."}}, status=400)
        removed, _ = ProjectMember.objects.filter(project=project, user=request.user).delete()
        if not removed:
            return Response({"error": {"code": "not_a_member", "message": "You are not a member of this project."}}, status=404)
        record("project.member_left", project, actor=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProjectCloneView(ProjectListCreateView):
    """
    POST /projects/<id>/clone/ {name?} -- a new project with the same repo,
    stack, database, runtime settings and plan, as a fresh project with its
    own trial. Secrets are NOT copied: a clone must never inherit another
    project's credentials. It starts empty, unless {backup_id} names a backup
    of the source: that goes in after the first deploy, with e-mail and
    scheduled jobs switched off. {stack_version} picks another version
    (not together with an Odoo backup: a database does not change version by itself).
    """

    def get_queryset(self):  # not a list endpoint
        return Project.objects.none()

    def create(self, request, *args, **kwargs):
        from environments.views import _project_region
        from projects.serializers import ProjectRuntimeConfigSerializer

        source = generics.get_object_or_404(
            Project.objects.alive().for_user(request.user).select_related("subscription__plan", "runtime_config", "github_installation"),
            id=kwargs["project_id"],
        )
        member = ProjectMember.objects.filter(project=source, user=request.user).first()
        if not request.user.is_superuser and (not member or member.role not in ADMIN_ROLES):
            return Response({"error": {"code": "forbidden", "message": "Only an owner or admin can clone a project."}}, status=403)
        gh = getattr(source, "github_installation", None)
        sub = getattr(source, "subscription", None)
        if not gh or not sub:
            return Response({"error": {"code": "not_clonable", "message": "This project has no repository or plan to copy."}}, status=400)

        from environments import backup_access
        from environments.models import BackupRecord
        from infrastructure.models import DeploymentRegion

        version = str(request.data.get("stack_version") or source.stack_version).strip()
        backup = None
        if request.data.get("backup_id"):
            backup = generics.get_object_or_404(BackupRecord.objects.exclude(storage_key="").select_related("environment__project"), pk=request.data["backup_id"], environment__project=source)
            if not backup_access.may_download(request.user, backup):
                return Response({"error": {"code": "backups_hidden", "message": backup_access.HIDDEN_MESSAGE}}, status=403)
            if source.stack == "odoo" and version != source.stack_version:
                return Response({"error": {"code": "version_differs", "message": "An Odoo database only works in its own version. Clone with the same version, or without data."}}, status=409)

        # Stay in the source's region when it is a selectable one; otherwise let placement choose.
        region = _project_region(source) or ""
        if not DeploymentRegion.objects.filter(code=region, is_active=True).exists():
            region = ""
        payload = {
            "name": (request.data.get("name") or f"{source.name} copy").strip()[:255],
            "stack": f"source:{source.source_stack.key}" if source.source_stack_id else source.stack, "stack_version": version, "database": source.database,
            "plan_id": str(sub.plan_id), "billing_period": sub.billing_period, "start_trial": dedicated.trial_allowed(sub.plan),
            "installation_id": gh.installation_id, "repo_full_name": gh.repo_full_name, "default_branch": gh.default_branch,
            "repo_source": "imported", "region": region,
            "staging_branches": list(source.environments.filter(kind="staging").values_list("branch", flat=True)),
        }
        if getattr(source, "runtime_config", None):
            payload["runtime_config"] = ProjectRuntimeConfigSerializer(source.runtime_config).data
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        project = serializer.save()
        record("project.cloned", project, actor=request.user, source_project_id=str(source.id), with_data=bool(backup))
        if backup:
            from environments.tasks import fill_clone

            production = project.environments.get(kind="production")
            transaction.on_commit(lambda: fill_clone.apply_async(args=[str(production.id), str(backup.id), str(request.user.id)], countdown=20))
        output = ProjectListSerializer(project, context=self.get_serializer_context())
        return Response(output.data, status=status.HTTP_201_CREATED)


class ProjectDetailView(generics.RetrieveDestroyAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ProjectListSerializer

    def get_queryset(self):
        return Project.objects.alive().for_user(self.request.user).select_related(
            "subscription", "subscription__plan", "runtime_config", "github_installation"
        )

    def destroy(self, request, *args, **kwargs):
        """
        Deleting is irreversible, so it takes three things: the project owner
        (or a platform superuser), the exact project name, and the one-time
        code emailed to the workspace owner by POST .../delete-request/.
        """
        from core.otp import verify_otp

        project = self.get_object()
        if not _is_project_owner(request.user, project):
            return Response({"error": {"code": "forbidden", "message": "Only the project owner can delete it."}}, status=403)
        if str(request.data.get("project_name", "")).strip() != project.name.strip():
            return Response({"error": {"code": "name_mismatch", "message": "Type the project's exact name to confirm."}}, status=400)
        if not verify_otp(DELETE_OTP_PURPOSE, str(project.id), str(request.data.get("code", "")).strip()):
            return Response({"error": {"code": "invalid_code", "message": "That code is invalid or has expired. Request a new one."}}, status=400)
        self.perform_destroy(project)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def perform_destroy(self, instance):
        delete_project(instance, self.request.user)


def delete_project(instance, actor, **detail):
    """Tear the project's environments down (best effort) and soft-delete it. Shared by the customer and the staff delete."""
    from deployment_engine.adapter import get_engine

    engine = get_engine()
    for environment in instance.environments.exclude(status__in=["stopped", "deleting"]):
        try:
            engine.delete(environment)
        except Exception:
            # Best-effort: a container that's already gone, or an engine
            # error, must never block deleting the project record. What
            # matters for server capacity is the status flip below, not
            # whether the teardown call itself succeeded.
            pass
        environment.status = "stopped"
        environment.save(update_fields=["status"])
    instance.soft_delete()
    from billing.providers.registry import card_provider_slug
    from billing.tasks import stop_charging_later

    sub = getattr(instance, "subscription", None)
    if sub:
        stop_charging_later(card_provider_slug(sub), sub.provider_subscription_id)
    if instance.server_requests.exists():
        from infrastructure.tasks import release_dedicated_server

        transaction.on_commit(lambda: release_dedicated_server.delay(str(instance.pk)), robust=True)  # the hourly check does it when this fails
    record("project.deleted", instance, actor=actor, **detail)


class ProjectMemberListView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ProjectMemberSerializer

    def get_queryset(self):
        project = generics.get_object_or_404(Project.objects.alive().for_user(self.request.user), id=self.kwargs["project_id"])
        return ProjectMember.objects.filter(project=project).select_related("user")


def _can_manage_team(user, project) -> bool:
    if user.is_superuser or project.workspace.owner_id == user.id:
        return True
    return project.members.filter(user=user, role__in=list(ADMIN_ROLES)).exists()


class ProjectMemberDetailView(APIView):
    """DELETE /projects/<id>/members/<member_id>/ -- remove a person from the team (and from the GitHub repository when they were added there).
    PATCH with {github_username} -- also invite them to the repository (an empty value takes them off it)."""

    permission_classes = [permissions.IsAuthenticated]

    def _member(self, request, project_id, member_id):
        project = generics.get_object_or_404(Project.objects.alive().for_user(request.user), id=project_id)
        member = generics.get_object_or_404(ProjectMember.objects.select_related("user", "project__workspace"), id=member_id, project=project)
        return project, member

    def delete(self, request, project_id, member_id):
        from projects import github_access

        project, member = self._member(request, project_id, member_id)
        if not _can_manage_team(request.user, project):
            return Response({"error": {"code": "forbidden", "message": "Only project owners/admins can remove people."}}, status=403)
        if member.role == "owner" or member.user_id == project.workspace.owner_id:
            return Response({"error": {"code": "cannot_remove_owner", "message": "The owner cannot be removed."}}, status=409)
        github = github_access.remove_member(member)
        record("project.member.removed", project, actor=request.user)
        member.delete()
        return Response({"removed": True, "github": github})

    def _set_role(self, request, project, member):
        """PATCH {custom_role_id}: give the person a named role of this workspace (null takes it away; their built-in role stays)."""
        from projects.models import CustomRole

        if member.role == "owner" or member.user_id == project.workspace.owner_id:
            return Response({"error": {"code": "cannot_change_owner", "message": "The owner's role cannot be changed."}}, status=409)
        rid = request.data.get("custom_role_id")
        if rid:
            role = generics.get_object_or_404(CustomRole, id=rid, workspace=project.workspace)
            member.custom_role, member.role = role, role.base_role
        else:
            member.custom_role = None
        member.save(update_fields=["custom_role", "role"])
        record("project.member.role_changed", project, actor=request.user)
        return Response({"role": member.role, "custom_role_id": str(member.custom_role_id) if member.custom_role_id else None, "custom_role_name": member.custom_role.name if member.custom_role_id else ""})

    def patch(self, request, project_id, member_id):
        from github_integration.client import valid_username
        from projects import github_access

        project, member = self._member(request, project_id, member_id)
        if not _can_manage_team(request.user, project):
            return Response({"error": {"code": "forbidden", "message": "Only project owners/admins can change this."}}, status=403)
        if "custom_role_id" in request.data:
            return self._set_role(request, project, member)
        username = str(request.data.get("github_username") or "").strip().lstrip("@")
        if username and not valid_username(username):
            return Response({"error": {"code": "bad_username", "message": "That is not a valid GitHub username."}}, status=400)
        if member.github_username and member.github_username.lower() != username.lower():
            github_access.remove_member(member)
        member.github_username, member.github_state = username, ""
        member.save(update_fields=["github_username", "github_state"])
        if username:
            github_access.invite_member(member)
            member.refresh_from_db()
        record("project.member.github_changed", project, actor=request.user)
        return Response({"github_username": member.github_username, "github_state": member.github_state})


class ProjectInvitationListCreateView(generics.ListCreateAPIView):
    permission_classes = [permissions.IsAuthenticated]

    def get_project(self):
        return generics.get_object_or_404(Project.objects.alive().for_user(self.request.user), id=self.kwargs["project_id"])

    def get_queryset(self):
        return ProjectInvitation.objects.filter(project=self.get_project()).select_related("invited_by")

    def get_serializer_class(self):
        return ProjectInvitationCreateSerializer if self.request.method == "POST" else ProjectInvitationSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["project"] = self.get_project()
        return context

    def create(self, request, *args, **kwargs):
        project = self.get_project()
        role = "owner" if project.workspace.owner_id == request.user.id else project.members.filter(user=request.user).values_list("role", flat=True).first()
        if role not in ADMIN_ROLES:
            return Response({"error": {"code": "forbidden", "message": "Only project owners/admins can invite users."}}, status=403)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data["role"] == "manager" and role != "owner":
            return Response({"error": {"code": "owner_only", "message": "Only the Owner can make someone a Manager."}}, status=403)
        invitation = serializer.save()
        record("project.invitation.created", invitation.project, actor=request.user)
        brand = BrandConfig.objects.first()
        product_name = brand.product_name if brand else "Runcify"
        invite_url = f"{settings.FRONTEND_URL}/invite?token={invitation.token}"
        send_platform_email(
            invitation.email,
            f"You were invited to {project.name}",
            f"{request.user.email} invited you to {project.name} on {product_name} as {invitation.role.replace('_', ' ')}.\n\nAccept the invitation:\n{invite_url}\n\nThis invitation expires on {invitation.expires_at:%Y-%m-%d}.",
        )
        output = ProjectInvitationSerializer(invitation)
        return Response(output.data, status=status.HTTP_201_CREATED)


class ProjectInvitationPreviewView(APIView):
    """GET ?token=...: what an invitation is for, so the page can say it before the person signs in. The token is the secret."""

    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth"

    def get(self, request):
        token = str(request.query_params.get("token", ""))[:64]
        inv = ProjectInvitation.objects.select_related("project", "invited_by").filter(token=token).first() if token else None
        if not inv:
            return Response({"error": {"code": "invitation_not_found", "message": "This invitation link is not valid."}}, status=404)
        from projects.roles import ROLES

        label = next((r[1] for r in ROLES if r[0] == inv.role), inv.role.replace("_", " ").title())
        return Response({
            "project_name": inv.project.name,
            "role": inv.role,
            "role_label": label,
            "invited_by": inv.invited_by.email,
            "email": inv.email,
            "expires_at": inv.expires_at,
            "expired": inv.expires_at <= timezone.now(),
            "accepted": inv.accepted_at is not None,
            "has_account": get_user_model().objects.filter(email__iexact=inv.email).exists(),
        })


class ProjectInvitationAcceptView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        token = request.data.get("token")
        invitation = generics.get_object_or_404(
            ProjectInvitation.objects.select_related("project"),
            token=token,
            accepted_at__isnull=True,
        )
        if invitation.expires_at <= timezone.now():
            return Response({"error": {"code": "invitation_expired", "message": "This invitation has expired."}}, status=400)
        if invitation.email.lower() != request.user.email.lower():
            return Response({"error": {"code": "wrong_user", "message": "Sign in with the invited email address to accept this invitation."}}, status=403)
        member, _ = ProjectMember.objects.update_or_create(
            project=invitation.project,
            user=request.user,
            defaults={"role": invitation.role, "github_username": invitation.github_username},
        )
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=["accepted_at"])
        if member.github_username:
            from projects import github_access

            github_access.invite_member(member)  # never raises
        record("project.invitation.accepted", invitation.project, actor=request.user)
        return Response({"accepted": True, "project_id": str(invitation.project.id)})


class ProjectRuntimeConfigView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get_project(self, request, project_id):
        return generics.get_object_or_404(Project.objects.alive().for_user(request.user), id=project_id)

    def get(self, request, project_id):
        project = self.get_project(request, project_id)
        config = getattr(project, "runtime_config", None)
        if not config:
            from projects.models import ProjectRuntimeConfig
            from projects.serializers import runtime_defaults_for_stack
            from projects.models import ProjectRuntimeConfig

            config = ProjectRuntimeConfig.objects.create(project=project, **runtime_defaults_for_stack(project.stack))
        return Response(ProjectRuntimeConfigSerializer(config).data)

    def patch(self, request, project_id):
        project = self.get_project(request, project_id)
        role = "owner" if project.workspace.owner_id == request.user.id else project.members.filter(user=request.user).values_list("role", flat=True).first()
        if request.user.is_superuser:
            role = "owner"
        if role not in ADMIN_ROLES:
            return Response({"error": {"code": "forbidden", "message": "Only owners/admins can update project runtime settings."}}, status=403)
        config = getattr(project, "runtime_config", None)
        if not config:
            from projects.models import ProjectRuntimeConfig
            from projects.serializers import runtime_defaults_for_stack

            config = ProjectRuntimeConfig.objects.create(project=project, **runtime_defaults_for_stack(project.stack))
        serializer = ProjectRuntimeConfigSerializer(config, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        record("project.runtime_config.updated", project, actor=request.user)
        return Response(serializer.data)


class ProjectEnterpriseView(APIView):
    """GET /projects/<id>/enterprise/ -- the Odoo Enterprise settings (the token is never returned).
    PATCH {enterprise_repo, enterprise_branch, enterprise_token} -- the customer's own Enterprise repository (only when the platform allows it)."""

    permission_classes = [permissions.IsAuthenticated]

    def _project(self, request, project_id):
        return generics.get_object_or_404(Project.objects.alive().for_user(request.user), id=project_id)

    @staticmethod
    def _data(project):
        from infrastructure import enterprise

        avail = enterprise.availability()
        return {"edition": project.edition, "repo": project.enterprise_repo, "branch": project.enterprise_branch, "has_token": bool(project.enterprise_token),
                "platform_source": avail["platform"], "own_source_allowed": avail["own_allowed"]}

    def get(self, request, project_id):
        return Response(self._data(self._project(request, project_id)))

    def patch(self, request, project_id):
        from infrastructure import enterprise

        project = self._project(request, project_id)
        if not _is_project_owner(request.user, project):
            return Response({"error": {"code": "forbidden", "message": "Only the project owner can change the Enterprise source."}}, status=403)
        if project.edition != "enterprise":
            return Response({"error": {"code": "not_enterprise", "message": "This is not an Odoo Enterprise project."}}, status=400)
        if not enterprise.availability()["own_allowed"]:
            return Response({"error": {"code": "not_allowed", "message": "This platform does not accept your own Enterprise repository."}}, status=400)
        repo = str(request.data.get("enterprise_repo", project.enterprise_repo)).strip()
        branch = str(request.data.get("enterprise_branch", project.enterprise_branch)).strip()
        if repo and not enterprise.SAFE_REPO.match(repo):
            return Response({"error": {"code": "bad_repo", "message": "Use owner/name."}}, status=400)
        if branch and not enterprise.SAFE_BRANCH.match(branch):
            return Response({"error": {"code": "bad_branch", "message": "That branch name is not valid."}}, status=400)
        project.enterprise_repo, project.enterprise_branch = repo, branch
        token = str(request.data.get("enterprise_token", "")).strip()
        if token:
            project.enterprise_token = token
        if not repo:
            project.enterprise_token = ""
        project.save(update_fields=["enterprise_repo", "enterprise_branch", "enterprise_token"])
        record("project.enterprise_changed", project, actor=request.user)
        return Response(self._data(project))


class EnterpriseAvailabilityView(APIView):
    """GET /projects/enterprise-availability/ -- can the platform serve Odoo Enterprise, and may a customer bring their own repository."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from infrastructure import enterprise

        return Response(enterprise.availability())


class RoleMatrixView(APIView):
    """GET /projects/role-matrix/ -- what each role may do, for the Team tab. Built from projects/roles.py, the same table the checks use."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from projects import roles

        return Response(roles.build())

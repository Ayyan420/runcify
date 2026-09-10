from django.conf import settings
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from branding.email_delivery import send_platform_email
from branding.models import BrandConfig
from projects.models import Project, ProjectInvitation, ProjectMember
from projects.serializers import (
    ProjectCreateSerializer,
    ProjectInvitationCreateSerializer,
    ProjectInvitationSerializer,
    ProjectListSerializer,
    ProjectMemberSerializer,
    ProjectRuntimeConfigSerializer,
)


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
            workspace = self.request.user.owned_workspaces.first()
            context["workspace"] = workspace
            brand = BrandConfig.objects.first()
            context["default_environment_domain"] = (
                brand.default_environment_domain if brand else "apps.example.com"
            )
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


class ProjectDetailView(generics.RetrieveDestroyAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ProjectListSerializer

    def get_queryset(self):
        return Project.objects.alive().for_user(self.request.user).select_related(
            "subscription", "subscription__plan", "runtime_config", "github_installation"
        )

    def perform_destroy(self, instance):
        from deployment_engine.adapter import get_engine

        engine = get_engine()
        for environment in instance.environments.exclude(status__in=["stopped", "deleting"]):
            try:
                engine.delete(environment)
            except Exception:
                # Best-effort: a container that's already gone, or an engine
                # error, must never block the customer from deleting their
                # own project record. What matters for server capacity is
                # the status flip below, not whether the teardown call
                # itself succeeded.
                pass
            environment.status = "stopped"
            environment.save(update_fields=["status"])
        instance.soft_delete()
        record("project.deleted", instance, actor=self.request.user)


class ProjectMemberListView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ProjectMemberSerializer

    def get_queryset(self):
        project = generics.get_object_or_404(Project.objects.alive().for_user(self.request.user), id=self.kwargs["project_id"])
        return ProjectMember.objects.filter(project=project).select_related("user")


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
        if role not in ["owner", "admin"]:
            return Response({"error": {"code": "forbidden", "message": "Only project owners/admins can invite users."}}, status=403)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invitation = serializer.save()
        record("project.invitation.created", invitation.project, actor=request.user)
        brand = BrandConfig.objects.first()
        product_name = brand.product_name if brand else "Runcify"
        invite_url = f"{settings.FRONTEND_URL}/login?invite={invitation.token}"
        send_platform_email(
            invitation.email,
            f"You were invited to {project.name}",
            f"{request.user.email} invited you to {project.name} on {product_name} as {invitation.role.replace('_', ' ')}.\n\nAccept the invitation:\n{invite_url}\n\nThis invitation expires on {invitation.expires_at:%Y-%m-%d}.",
        )
        output = ProjectInvitationSerializer(invitation)
        return Response(output.data, status=status.HTTP_201_CREATED)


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
        ProjectMember.objects.update_or_create(
            project=invitation.project,
            user=request.user,
            defaults={"role": invitation.role},
        )
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=["accepted_at"])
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
            from projects.serializers import runtime_defaults_for_stack
            from projects.models import ProjectRuntimeConfig

            config = ProjectRuntimeConfig.objects.create(project=project, **runtime_defaults_for_stack(project.stack))
        return Response(ProjectRuntimeConfigSerializer(config).data)

    def patch(self, request, project_id):
        project = self.get_project(request, project_id)
        role = "owner" if project.workspace.owner_id == request.user.id else project.members.filter(user=request.user).values_list("role", flat=True).first()
        if request.user.is_superuser:
            role = "owner"
        if role not in ["owner", "admin"]:
            return Response({"error": {"code": "forbidden", "message": "Only owners/admins can update project runtime settings."}}, status=403)
        config = getattr(project, "runtime_config", None)
        if not config:
            from projects.serializers import runtime_defaults_for_stack

            config = ProjectRuntimeConfig.objects.create(project=project, **runtime_defaults_for_stack(project.stack))
        serializer = ProjectRuntimeConfigSerializer(config, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        record("project.runtime_config.updated", project, actor=request.user)
        return Response(serializer.data)

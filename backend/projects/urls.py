from django.urls import path

from environments.views import (
    ProjectDevelopmentEnvironmentCreateView,
    ProjectEnvironmentListView,
    ProjectStagingEnvironmentCreateView,
)
from projects.advanced import FeaturesView, NotificationWebhooksView, NotificationWebhookTestView, GithubCollaboratorsView, GithubUserSearchView, RevisionView, StagingAccessView, ProjectStagingPrefixView, CustomRoleDetailView, CustomRoleView, ProjectAddressView, ProjectGithubStatusView, ProjectVersionView
from projects.views import (
    ProjectCloneView,
    ProjectDeleteRequestView,
    ProjectLeaveView,
    ProjectDetailView,
    EnterpriseAvailabilityView,
    ProjectEnterpriseView,
    ProjectInvitationAcceptView,
    ProjectInvitationListCreateView,
    ProjectListCreateView,
    ProjectMemberDetailView,
    ProjectMemberListView,
    RoleMatrixView,
    ProjectRuntimeConfigView,
)

urlpatterns = [
    path("", ProjectListCreateView.as_view(), name="project-list-create"),
    path("role-matrix/", RoleMatrixView.as_view(), name="role-matrix"),
    path("roles/", CustomRoleView.as_view(), name="custom-roles"),
    path("roles/<uuid:role_id>/", CustomRoleDetailView.as_view(), name="custom-role"),
    path("enterprise-availability/", EnterpriseAvailabilityView.as_view(), name="enterprise-availability"),
    path("<uuid:pk>/", ProjectDetailView.as_view(), name="project-detail"),
    path("<uuid:project_id>/delete-request/", ProjectDeleteRequestView.as_view(), name="project-delete-request"),
    path("<uuid:project_id>/enterprise/", ProjectEnterpriseView.as_view(), name="project-enterprise"),
    path("<uuid:project_id>/version/", ProjectVersionView.as_view(), name="project-version"),
    path("<uuid:project_id>/staging-prefix/", ProjectStagingPrefixView.as_view(), name="project-staging-prefix"),
    path("<uuid:project_id>/address/", ProjectAddressView.as_view(), name="project-address"),
    path("<uuid:project_id>/github-status/", ProjectGithubStatusView.as_view(), name="project-github-status"),
    path("<uuid:project_id>/features/", FeaturesView.as_view(), name="project-features"),
    path("<uuid:project_id>/revision/", RevisionView.as_view(), name="project-revision"),
    path("<uuid:project_id>/webhooks/", NotificationWebhooksView.as_view(), name="project-webhooks"),
    path("<uuid:project_id>/webhooks/<uuid:webhook_id>/", NotificationWebhooksView.as_view(), name="project-webhook"),
    path("<uuid:project_id>/webhooks/<uuid:webhook_id>/test/", NotificationWebhookTestView.as_view(), name="project-webhook-test"),
    path("<uuid:project_id>/staging-access/", StagingAccessView.as_view(), name="project-staging-access"),
    path("<uuid:project_id>/github-collaborators/", GithubCollaboratorsView.as_view(), name="project-github-collaborators"),
    path("<uuid:project_id>/github-collaborators/<str:username>/", GithubCollaboratorsView.as_view(), name="project-github-collaborator"),
    path("<uuid:project_id>/github-users/", GithubUserSearchView.as_view(), name="project-github-users"),
    path("<uuid:project_id>/leave/", ProjectLeaveView.as_view(), name="project-leave"),
    path("<uuid:project_id>/clone/", ProjectCloneView.as_view(), name="project-clone"),
    path(
        "<uuid:project_id>/environments/",
        ProjectEnvironmentListView.as_view(),
        name="project-environment-list",
    ),
    path(
        "<uuid:project_id>/environments/development/",
        ProjectDevelopmentEnvironmentCreateView.as_view(),
        name="project-environment-development-create",
    ),
    path(
        "<uuid:project_id>/environments/staging/",
        ProjectStagingEnvironmentCreateView.as_view(),
        name="project-environment-staging-create",
    ),
    path("<uuid:project_id>/members/", ProjectMemberListView.as_view(), name="project-member-list"),
    path("<uuid:project_id>/members/<uuid:member_id>/", ProjectMemberDetailView.as_view(), name="project-member-detail"),
    path("<uuid:project_id>/runtime-config/", ProjectRuntimeConfigView.as_view(), name="project-runtime-config"),
    path("<uuid:project_id>/invitations/", ProjectInvitationListCreateView.as_view(), name="project-invitation-list-create"),
    path("invitations/accept/", ProjectInvitationAcceptView.as_view(), name="project-invitation-accept"),
]

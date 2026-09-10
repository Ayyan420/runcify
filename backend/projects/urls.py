from django.urls import path

from environments.views import (
    ProjectDevelopmentEnvironmentCreateView,
    ProjectEnvironmentListView,
    ProjectStagingEnvironmentCreateView,
)
from projects.views import (
    ProjectDetailView,
    ProjectInvitationAcceptView,
    ProjectInvitationListCreateView,
    ProjectListCreateView,
    ProjectMemberListView,
    ProjectRuntimeConfigView,
)

urlpatterns = [
    path("", ProjectListCreateView.as_view(), name="project-list-create"),
    path("<uuid:pk>/", ProjectDetailView.as_view(), name="project-detail"),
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
    path("<uuid:project_id>/runtime-config/", ProjectRuntimeConfigView.as_view(), name="project-runtime-config"),
    path("<uuid:project_id>/invitations/", ProjectInvitationListCreateView.as_view(), name="project-invitation-list-create"),
    path("invitations/accept/", ProjectInvitationAcceptView.as_view(), name="project-invitation-accept"),
]

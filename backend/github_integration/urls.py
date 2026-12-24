from django.urls import path

from github_integration.views import (
    GitHubCallbackView,
    GitHubCreateRepoView,
    GitHubDetectStackView,
    GitHubInstallationsView,
    GitHubInstallUrlView,
    GitHubOAuthUrlView,
    GitHubOwnersView,
    GitHubReposView,
    GitHubTemplatesView,
)

urlpatterns = [
    path("install-url/", GitHubInstallUrlView.as_view(), name="github-install-url"),
    path("callback/", GitHubCallbackView.as_view(), name="github-callback"),
    path("installations/", GitHubInstallationsView.as_view(), name="github-installations"),
    path("repos/", GitHubReposView.as_view(), name="github-repos"),
    path("templates/", GitHubTemplatesView.as_view(), name="github-templates"),
    path("oauth-url/", GitHubOAuthUrlView.as_view(), name="github-oauth-url"),
    path("owners/", GitHubOwnersView.as_view(), name="github-owners"),
    path("create-repo/", GitHubCreateRepoView.as_view(), name="github-create-repo"),
    path("detect-stack/", GitHubDetectStackView.as_view(), name="github-detect-stack"),
]

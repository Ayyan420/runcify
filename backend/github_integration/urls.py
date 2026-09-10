from django.urls import path

from github_integration.views import (
    GitHubCallbackView,
    GitHubCreateRepoView,
    GitHubInstallationsView,
    GitHubInstallUrlView,
    GitHubOAuthUrlView,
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
    path("create-repo/", GitHubCreateRepoView.as_view(), name="github-create-repo"),
]

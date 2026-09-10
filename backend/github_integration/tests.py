import base64
from unittest.mock import patch

from django.test import TestCase

from github_integration.client import GitHubIntegrationError, ensure_dockerfile


class EnsureDockerfileTests(TestCase):
    """
    docs/dev/06-odoo-pipeline.md: the customer's repo should never need its
    own Dockerfile for an Odoo deploy -- environments/odoo_tasks.py calls
    this once per deploy to fill one in automatically, the first time only.
    ensure_dockerfile() itself is generic about *what* gets committed (the
    caller owns the real Dockerfile content and any extra files it needs
    alongside it) -- these tests exercise that generic commit/no-op
    behavior, not Odoo specifics, which live in environments/tests.py.
    """

    @patch("github_integration.client.installation_access_token", return_value="tok")
    @patch("github_integration.client._github_request")
    def test_does_nothing_when_dockerfile_already_exists(self, mock_request, mock_token):
        mock_request.return_value = {"sha": "existing-file-sha"}

        result = ensure_dockerfile(
            installation_id="123", repo_full_name="acme/odoo-addons", branch="main",
            path=".", dockerfile_content="FROM odoo:17.0\n",
        )

        self.assertIsNone(result)
        mock_request.assert_called_once()
        self.assertEqual(mock_request.call_args.args[0], "GET")

    @patch("github_integration.client.installation_access_token", return_value="tok")
    @patch("github_integration.client._github_request")
    def test_commits_dockerfile_when_missing(self, mock_request, mock_token):
        mock_request.side_effect = [
            GitHubIntegrationError("GitHub API error 404: Not Found"),
            {"commit": {"sha": "new-commit-sha"}},
        ]

        result = ensure_dockerfile(
            installation_id="123", repo_full_name="acme/odoo-addons", branch="main",
            path=".", dockerfile_content="FROM odoo:17.0\nCOPY . /mnt/extra-addons\n",
        )

        self.assertEqual(result, "new-commit-sha")
        self.assertEqual(mock_request.call_count, 2)
        put_call = mock_request.call_args_list[1]
        self.assertEqual(put_call.args[0], "PUT")
        content = base64.b64decode(put_call.kwargs["json"]["content"]).decode()
        self.assertEqual(content, "FROM odoo:17.0\nCOPY . /mnt/extra-addons\n")

    @patch("github_integration.client.installation_access_token", return_value="tok")
    @patch("github_integration.client._github_request")
    def test_commits_extra_files_before_the_dockerfile(self, mock_request, mock_token):
        mock_request.side_effect = [
            GitHubIntegrationError("GitHub API error 404: Not Found"),
            {"commit": {"sha": "entrypoint-commit-sha"}},
            {"commit": {"sha": "dockerfile-commit-sha"}},
        ]

        result = ensure_dockerfile(
            installation_id="123", repo_full_name="acme/odoo-addons", branch="main",
            path=".", dockerfile_content="FROM odoo:17.0\n",
            extra_files={"runcify-entrypoint.sh": "#!/bin/bash\necho hi\n"},
        )

        # The Dockerfile's own commit is what actually gets deployed --
        # it's on top of the entrypoint commit on the same branch, so it
        # already contains both files.
        self.assertEqual(result, "dockerfile-commit-sha")
        self.assertEqual(mock_request.call_count, 3)
        entrypoint_call = mock_request.call_args_list[1]
        self.assertIn("/contents/runcify-entrypoint.sh", entrypoint_call.args[1])
        entrypoint_content = base64.b64decode(entrypoint_call.kwargs["json"]["content"]).decode()
        self.assertEqual(entrypoint_content, "#!/bin/bash\necho hi\n")
        dockerfile_call = mock_request.call_args_list[2]
        self.assertIn("/contents/Dockerfile", dockerfile_call.args[1])

    @patch("github_integration.client.installation_access_token", return_value="tok")
    @patch("github_integration.client._github_request")
    def test_uses_subdirectory_for_path(self, mock_request, mock_token):
        mock_request.side_effect = [
            GitHubIntegrationError("GitHub API error 404: Not Found"),
            {"commit": {"sha": "new-commit-sha"}},
        ]

        ensure_dockerfile(
            installation_id="123", repo_full_name="acme/odoo-addons", branch="main",
            path="addons", dockerfile_content="FROM odoo:17.0\n",
        )

        put_call = mock_request.call_args_list[1]
        self.assertIn("/contents/addons/Dockerfile", put_call.args[1])

    @patch("github_integration.client.installation_access_token", return_value="tok")
    @patch("github_integration.client._github_request")
    def test_reraises_non_404_errors(self, mock_request, mock_token):
        mock_request.side_effect = GitHubIntegrationError("GitHub API error 401: Bad credentials")

        with self.assertRaises(GitHubIntegrationError):
            ensure_dockerfile(
                installation_id="123", repo_full_name="acme/odoo-addons", branch="main",
                path=".", dockerfile_content="FROM odoo:17.0\n",
            )

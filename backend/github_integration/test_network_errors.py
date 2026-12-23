from unittest.mock import patch

import requests
from django.test import SimpleTestCase

from github_integration.client import GitHubIntegrationError, list_branches


class NetworkErrorTests(SimpleTestCase):
    def test_a_timeout_becomes_a_github_error_not_a_crash(self):
        with patch("github_integration.client.installation_access_token", return_value="t"), \
             patch("requests.get", side_effect=requests.exceptions.ReadTimeout("slow")):
            with self.assertRaises(GitHubIntegrationError) as ctx:
                list_branches(installation_id="1", repo_full_name="a/b")
        self.assertIn("could not be reached", str(ctx.exception))

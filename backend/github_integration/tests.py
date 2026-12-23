import base64
import hashlib
import hmac
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from billing.models import Plan, Subscription
from environments.models import Environment
from github_integration.client import GitHubIntegrationError, ensure_dockerfile
from projects.models import GitHubInstallation, Project
from workspaces.models import Workspace

WEBHOOK_SECRET = "test-webhook-secret"


def _signed_post(client, payload: dict, event: str, delivery_id: str = "delivery-1"):
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return client.post(
        "/api/webhooks/github/", data=body, content_type="application/json",
        HTTP_X_GITHUB_EVENT=event, HTTP_X_GITHUB_DELIVERY=delivery_id, HTTP_X_HUB_SIGNATURE_256=sig,
    )


@override_settings(GITHUB_APP_WEBHOOK_SECRET=WEBHOOK_SECRET)
class GitHubPushWebhookInstallationLookupTests(TestCase):
    """
    github_integration/webhooks.py's _find_installation(): a real,
    signature-valid push webhook sent to this exact endpoint during a live
    test session matched a *soft-deleted* project's GitHubInstallation row
    instead of the live one, because every lookup here used to be a bare
    GitHubInstallation.objects.filter(repo_full_name=...).first() -- no
    exclusion of deleted projects, no use of the payload's own
    installation id to disambiguate when more than one project happens to
    share a repo_full_name (this platform's own test data alone had over
    a dozen projects pointed at one real repo).
    """

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="WS", owner=self.owner)
        self.plan = Plan.objects.create(
            name="Starter", stack="any",
            production_cpu=1, production_ram_mb=1024, production_workers=0,
            staging_cpu=1, staging_ram_mb=1024, storage_gb=10,
            included_staging_count=1, backup_retention_daily=7, backup_retention_weekly=4,
            scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000,
        )

    def _project(self, name, installation_id, deleted=False):
        project = Project.objects.create(workspace=self.workspace, name=name, stack="node", database="postgres")
        if deleted:
            from django.utils import timezone

            project.deleted_at = timezone.now()
            project.save(update_fields=["deleted_at"])
        GitHubInstallation.objects.create(
            project=project, installation_id=installation_id, repo_full_name="acme/shared-repo",
            default_branch="main", repo_source="imported", webhook_secret="",
        )
        Subscription.objects.create(project=project, plan=self.plan, status="active")
        Environment.objects.create(project=project, kind="production", branch="main")
        return project

    def _push_payload(self, installation_id=None):
        payload = {
            "ref": "refs/heads/main",
            "before": "a" * 40,
            "after": "b" * 40,
            "repository": {"full_name": "acme/shared-repo"},
            "head_commit": {"id": "b" * 40, "message": "test", "url": "", "author": {"name": "QA", "email": "qa@example.com"}},
        }
        if installation_id:
            payload["installation"] = {"id": int(installation_id)}
        return payload

    def test_deleted_projects_installation_is_never_matched(self):
        self._project("Deleted Project", installation_id="1111", deleted=True)
        live_project = self._project("Live Project", installation_id="2222")

        with patch("github_integration.webhooks.trigger_deployment") as mock_trigger:
            res = _signed_post(self.client, self._push_payload(), "push")

        self.assertEqual(res.status_code, 202, res.content)
        mock_trigger.assert_called_once()
        called_environment = mock_trigger.call_args.args[0]
        self.assertEqual(called_environment.project_id, live_project.id)

    def test_a_branch_with_a_slash_deploys_and_a_tag_never_does(self):
        project = self._project("Slashes", installation_id="3333")
        feature = Environment.objects.create(project=project, kind="development", branch="feature/login")
        payload = {**self._push_payload("3333"), "ref": "refs/heads/feature/login"}
        with patch("github_integration.webhooks.trigger_deployment") as trigger:
            _signed_post(self.client, payload, "push")
            self.assertEqual(trigger.call_args.args[0].pk, feature.pk)
            trigger.reset_mock()
            res = _signed_post(self.client, {**payload, "ref": "refs/tags/main"}, "push")
        self.assertEqual(res.json(), {"ignored": "not a branch"})
        trigger.assert_not_called()

    def test_installation_id_in_payload_disambiguates_between_two_live_projects(self):
        # Two LIVE projects legitimately share a repo_full_name -- the
        # payload's own installation id must be the tiebreaker, not
        # whichever row the database happens to return first.
        self._project("Project A", installation_id="1111")
        project_b = self._project("Project B", installation_id="2222")

        with patch("github_integration.webhooks.trigger_deployment") as mock_trigger:
            res = _signed_post(self.client, self._push_payload(installation_id="2222"), "push")

        self.assertEqual(res.status_code, 202, res.content)
        called_environment = mock_trigger.call_args.args[0]
        self.assertEqual(called_environment.project_id, project_b.id)

    def test_no_live_installation_is_ignored_not_errored(self):
        self._project("Deleted Only", installation_id="1111", deleted=True)

        res = _signed_post(self.client, self._push_payload(), "push")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["ignored"], "no matching installation")

    def test_invalid_signature_is_rejected(self):
        self._project("Live Project", installation_id="2222")
        body = json.dumps(self._push_payload()).encode()

        res = self.client.post(
            "/api/webhooks/github/", data=body, content_type="application/json",
            HTTP_X_GITHUB_EVENT="push", HTTP_X_GITHUB_DELIVERY="d1",
            HTTP_X_HUB_SIGNATURE_256="sha256=" + "0" * 64,
        )

        self.assertEqual(res.status_code, 403)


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

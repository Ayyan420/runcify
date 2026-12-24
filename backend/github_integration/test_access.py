"""One customer must never reach another customer's repositories through the App's token."""
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from github_integration import access, client
from github_integration.models import GitHubInstallationLink
from projects.models import GitHubInstallation, Project, ProjectMember
from workspaces.models import Workspace

PLAN = dict(name="P", stack="any", production_cpu=1, production_ram_mb=1024, production_workers=0, staging_cpu=1, staging_ram_mb=1024, storage_gb=10, included_staging_count=1,
            backup_retention_daily=7, backup_retention_weekly=4, scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000)
INSTALLS = [{"id": "11", "account": "alice", "account_id": 1}, {"id": "22", "account": "acme", "account_id": 9}]


class AccessTests(TestCase):
    def setUp(self):
        self.alice, self.mallory = User.objects.create_user("alice@x.test", "pw-Alice-1!"), User.objects.create_user("mallory@x.test", "pw-Mallory-1!")
        with mock.patch.object(client, "whoami", return_value={"id": 1, "login": "alice"}), mock.patch.object(client, "user_installations", return_value=INSTALLS), \
                mock.patch.object(client, "user_installation_repos", return_value=["acme/shop"]):
            access.connect(self.alice, "token")
        self.api = APIClient()
        self.api.force_authenticate(self.mallory)

    def test_a_guessed_installation_id_gives_nothing(self):
        self.assertFalse(access.may_use(self.mallory, "11", "alice/secret"))
        with mock.patch.object(client, "list_installation_repos") as listing:
            self.assertEqual(self.api.get("/api/github/repos/?installation_id=11").status_code, 403)
            listing.assert_not_called()

    def test_a_link_nobody_confirmed_counts_for_nothing(self):
        GitHubInstallationLink.objects.create(user=self.mallory, installation_id="11", all_repos=True, account="alice")
        self.assertFalse(access.may_use(self.mallory, "11", "alice/secret"))
        self.assertEqual(self.api.get("/api/github/installations/").json()["installations"], [])

    def test_the_old_callback_that_believed_the_browser_is_gone(self):
        self.assertEqual(self.api.get("/api/github/callback/?installation_id=11").status_code, 404)

    def test_in_a_company_only_the_repositories_the_person_may_open(self):
        self.assertTrue(access.may_use(self.alice, "11", "alice/anything"))
        self.assertFalse(access.may_use(self.alice, "11", "acme/payroll"))
        self.assertTrue(access.may_use(self.alice, "22", "Acme/Shop"))
        self.assertFalse(access.may_use(self.alice, "22", "acme/payroll"))
        rows = [{"full_name": "acme/shop"}, {"full_name": "acme/payroll"}]
        with mock.patch.object(client, "list_installation_repos", return_value=rows):
            self.assertEqual(access.visible_repos(self.alice, "22"), rows[:1])

    def test_access_that_ended_at_github_ends_here(self):
        with mock.patch.object(client, "whoami", return_value={"id": 1}), mock.patch.object(client, "user_installations", return_value=INSTALLS[:1]):
            access.connect(self.alice, "token")
        self.assertFalse(access.may_use(self.alice, "22", "acme/shop"))

    def test_a_project_with_someone_elses_repository_is_refused(self):
        from billing.models import Plan

        Workspace.objects.create(name="m", owner=self.mallory)
        plan = Plan.objects.create(**PLAN)
        body = {"name": "steal", "stack": "node", "stack_version": "22", "database": "none", "plan_id": str(plan.id), "billing_period": "monthly", "default_branch": "main", "staging_branches": []}
        for installation, repo in (("11", "alice/secret"), ("22", "acme/shop"), ("11", "alice/../x")):
            res = self.api.post("/api/projects/", {**body, "installation_id": installation, "repo_full_name": repo}, format="json")
            self.assertEqual(res.status_code, 400, repo)
            self.assertIn("repo_full_name", str(res.json()))
        self.assertEqual(Project.objects.count(), 0)

    def test_an_admin_of_a_project_may_clone_it_and_a_viewer_may_not(self):
        project = Project.objects.create(workspace=Workspace.objects.create(name="a", owner=self.alice), name="shop", stack="node")
        GitHubInstallation.objects.create(project=project, installation_id="11", repo_full_name="alice/shop")
        member = ProjectMember.objects.create(project=project, user=self.mallory, role="viewer")
        self.assertFalse(access.may_use(self.mallory, "11", "alice/shop"))
        member.role = "admin"
        member.save()
        self.assertTrue(access.may_use(self.mallory, "11", "alice/shop"))
        self.assertFalse(access.may_use(self.mallory, "11", "alice/secret"))

    def test_the_sign_in_at_github_must_be_started_by_the_same_person(self):
        state = access.new_state(self.alice)
        with mock.patch("github_integration.views.exchange_oauth_code") as exchange:
            for bad in ("", "x", state):
                self.assertEqual(self.api.post("/api/github/owners/", {"code": "c", "state": bad}, format="json").status_code, 400)
            exchange.assert_not_called()
        self.assertTrue(access.take_state(self.alice, state))
        self.assertFalse(access.take_state(self.alice, state))

    def test_stack_detection_needs_a_sign_in_and_reads_only_what_is_theirs(self):
        body = {"repo_full_name": "alice/secret", "installation_id": "11"}
        self.assertEqual(APIClient().post("/api/github/detect-stack/", body, format="json").status_code, 401)
        with mock.patch.object(client, "installation_access_token") as token:
            self.assertEqual(self.api.post("/api/github/detect-stack/", body, format="json").status_code, 200)
            token.assert_not_called()

    def test_an_installation_id_is_a_number(self):
        with self.assertRaises(client.GitHubIntegrationError):
            client.installation_access_token("1/../../users")

    def test_a_new_repository_becomes_usable_when_the_app_reaches_it(self):
        with mock.patch.object(client, "repo_installation", return_value=None):
            self.assertEqual(access.created_repo(self.mallory, "org/new"), "")
        with mock.patch.object(client, "repo_installation", return_value={"id": "33", "account": "org"}):
            self.assertEqual(access.created_repo(self.mallory, "org/new"), "33")
        self.assertTrue(access.may_use(self.mallory, "33", "org/new"))
        self.assertFalse(access.may_use(self.mallory, "33", "org/other"))


@override_settings(GITHUB_APP_WEBHOOK_SECRET="s")
class SharedRepositoryTests(TestCase):
    def test_a_push_deploys_every_project_of_the_repository_even_without_a_message(self):
        import hashlib
        import hmac
        import json

        from billing.models import Plan, Subscription
        from environments.models import Deployment, Environment

        owner = User.objects.create_user("o@x.test", "pw-Owner-1!")
        ws = Workspace.objects.create(name="w", owner=owner)
        plan = Plan.objects.create(**PLAN)
        for name in ("one", "clone"):
            p = Project.objects.create(workspace=ws, name=name, stack="node")
            Subscription.objects.create(project=p, plan=plan, status="active")
            GitHubInstallation.objects.create(project=p, installation_id="7", repo_full_name="a/b")
            Environment.objects.create(project=p, kind="production", branch="main")
        body = json.dumps({"ref": "refs/heads/main", "after": "a" * 40, "repository": {"full_name": "a/b"}, "installation": {"id": 7}, "head_commit": {"message": ""}})
        sent = dict(content_type="application/json", HTTP_X_GITHUB_EVENT="push", HTTP_X_GITHUB_DELIVERY="d1", HTTP_X_HUB_SIGNATURE_256="sha256=" + hmac.new(b"s", body.encode(), hashlib.sha256).hexdigest())
        with mock.patch("environments.tasks.run_deployment.delay"):
            self.assertEqual(self.client.post("/api/webhooks/github/", body, **sent).status_code, 202)
            self.client.post("/api/webhooks/github/", body, **sent)  # GitHub sends some twice
        self.assertEqual(sorted(Deployment.objects.values_list("environment__project__name", flat=True)), ["clone", "one"])

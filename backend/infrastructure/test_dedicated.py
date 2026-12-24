"""A paid plan with its own server buys that server, once, and removes it with the project. The cloud is a stand-in."""
import os
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from accounts.mfa import login_as_verified_staff
from billing.models import PlanServerSize, Subscription
from branding.models import PlatformConfig
from core.test_eusol_gaps import Base
from environments.models import Deployment
from infrastructure import cloud, dedicated
from infrastructure.models import CloudProviderAccount, DeploymentRegion, ManagedDnsRecord, Server, ServerProvisionRequest
from infrastructure.tasks import provision_server, release_dedicated_server
from projects.models import Project


class FakeCloud:
    made, removed, ram, broken = [], [], 8192, ""

    def __init__(self, token):
        pass

    def type_specs(self, type_id):
        return {"cpu": 4, "ram_mb": self.ram, "disk_gb": 160, "monthly_cents": 4800}

    def create(self, **kw):
        if self.broken:
            raise cloud.ProvisioningError(self.broken)
        FakeCloud.made.append(kw["type_id"])
        return {"id": 100 + len(FakeCloud.made)}

    def get(self, instance_id):
        return {"status": "running", "ipv4": [f"203.0.113.{instance_id}"]}

    def delete(self, instance_id):
        FakeCloud.removed.append(instance_id)


@override_settings(ALLOW_CLOUD_PROVISIONING=True)
class DedicatedTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        FakeCloud.made, FakeCloud.removed, FakeCloud.ram, FakeCloud.broken = [], [], 8192, ""
        PlatformConfig.objects.all().delete()
        self.config = PlatformConfig.objects.create(auto_buy_dedicated_servers=True, max_auto_servers=2)
        self.account = CloudProviderAccount.objects.create(name="lin", provider="linode", credential_secret_ref="env:TEST_DED_TOKEN")
        self.region = DeploymentRegion.objects.create(code="eu", label="Europe", provider_account=self.account, provider_region="eu-central")
        self.big = self.make_plan(name="Own server", requires_dedicated_server=True, production_ram_mb=4096, staging_ram_mb=1024, allow_trial=True)
        PlanServerSize.objects.create(plan=self.big, provider="linode", size="g6-standard-4")
        self.triggered = []

        def deploy(env, **kw):
            self.triggered.append((env.kind, env.server.name if env.server_id else None))

        later = lambda task: mock.patch.object(task, "delay", side_effect=lambda *a: task(*a))  # noqa: E731
        self.alert = mock.Mock()
        for patch in (mock.patch.dict(os.environ, {"TEST_DED_TOKEN": "t"}), mock.patch.dict(cloud.CLIENTS, {"linode": FakeCloud}), mock.patch("infrastructure.cloud.install_proxy"),
                      mock.patch("infrastructure.cloud.deploy_key_path", return_value="/k"), mock.patch("infrastructure.cloud.public_key_for", return_value="ssh-ed25519 A"),
                      mock.patch.object(cloud.provision, "__kwdefaults__", {"sleep": lambda s: None, "ready": lambda ip, key: True, "client_factory": None}),
                      mock.patch("infrastructure.dedicated.alert_operator", self.alert), mock.patch("environments.tasks.trigger_deployment", side_effect=deploy),
                      later(provision_server), later(release_dedicated_server)):
            patch.start()
            self.addCleanup(patch.stop)

    def create(self, **kw):
        body = self.payload(plan_id=str(self.big.id), start_trial=False, region="eu", staging_branches=["staging"], **kw)
        with self.captureOnCommitCallbacks(execute=True):
            return self.api.post("/api/projects/", body, format="json")

    def new_project(self):
        res = self.create()
        self.assertEqual(res.status_code, 201, res.content)
        return Project.objects.get(pk=res.json()["id"])

    def pay(self, project, event="evt"):
        from billing.test_pricing import StripeBase

        with mock.patch("billing.providers.stripe_provider.StripeProvider.paid_until", return_value=None), self.captureOnCommitCallbacks(execute=True):
            res = StripeBase.send(self, "checkout.session.completed", {"id": "cs", "subscription": f"sub_{project.pk}", "client_reference_id": str(project.subscription.id)}, event)
        self.assertEqual(res.status_code, 200, res.content)

    def test_from_payment_to_deletion(self):
        project = self.new_project()
        self.assertEqual((FakeCloud.made, project.subscription.status, project.region_code), ([], "awaiting_payment", "eu"))
        self.assertEqual({e.server_id for e in project.environments.all()}, {None})
        self.pay(project)
        self.assertEqual(FakeCloud.made, ["g6-standard-4"])
        server = Server.objects.get(provision_request__project=project)
        self.assertEqual((server.is_dedicated, server.dedicated_to_workspace, server.region), (True, self.ws, "eu"))
        self.assertEqual(sorted(self.triggered), [("production", server.name), ("staging", server.name)])
        self.pay(project, "evt2")  # another message, and the hourly check: no second server
        dedicated.check()
        self.assertEqual(len(FakeCloud.made), 1)

        from projects.views import delete_project

        env = project.environments.first()
        ManagedDnsRecord.objects.create(fqdn="x.apps.example.com", content=server.hostname_or_ip, environment_id=env.pk)
        with mock.patch("stripe.Subscription.cancel"), self.captureOnCommitCallbacks(execute=True):
            delete_project(Project.objects.get(pk=project.pk), self.owner)
        self.assertEqual(FakeCloud.removed, [101])
        server.refresh_from_db()
        self.assertEqual((server.status, dedicated.bought(), ManagedDnsRecord.objects.count()), ("decommissioned", 0, 0))

    def test_nothing_is_bought_without_a_payment_or_when_it_is_off(self):
        self.assertIn("start_trial", self.api.post("/api/projects/", self.payload(plan_id=str(self.big.id), start_trial=True, region="eu"), format="json").json())
        plans = self.client.get("/api/billing/plans/").json()
        self.assertFalse(next(p for p in (plans["results"] if isinstance(plans, dict) else plans) if p["name"] == "Own server")["allow_trial"])
        project = self.new_project()
        dedicated.check()
        dedicated.ensure_server(project)
        self.config.auto_buy_dedicated_servers = False
        self.config.save()
        self.pay(project)
        self.assertEqual(self.create().status_code, 400)
        self.assertEqual(FakeCloud.made, [])
        by_hand = Server.objects.create(name="mine", provider="other", region="eu", hostname_or_ip="203.0.113.77", total_cpu=8, total_ram_mb=16384, total_disk_gb=500, is_dedicated=True, dedicated_to_workspace=self.ws)
        with self.captureOnCommitCallbacks(execute=True):
            dedicated.check()  # staff added one: it starts there
        self.assertEqual({e.server for e in project.environments.all()}, {by_hand})
        self.assertEqual(len(self.triggered), 2)

    def test_the_limit_stops_a_sale_before_the_customer_pays(self):
        for _ in range(2):
            self.pay(self.new_project(), f"evt{_}")
        self.assertEqual(len({s.pk for s in Server.objects.filter(is_dedicated=True)}), 2)  # each project its own
        self.assertEqual(self.create().status_code, 400)
        self.assertIn("limit", self.alert.call_args.args[1])

    def test_a_failure_is_tried_three_times_and_staff_know(self):
        FakeCloud.broken = "no money"
        project = self.new_project()
        self.pay(project)
        self.assertEqual(dedicated.progress(project.__class__.objects.get(pk=project.pk)), "delayed")
        for _ in range(4):
            with self.captureOnCommitCallbacks(execute=True):
                dedicated.check()
        self.assertEqual(ServerProvisionRequest.objects.filter(project=project, status="failed").count(), 3)
        self.assertTrue(any("no money" in c.args[1] for c in self.alert.call_args_list))
        self.assertTrue(any("has no server" in c.args[0] for c in self.alert.call_args_list))
        self.assertEqual(project.notifications.filter(title__contains="longer").count(), 1)

    def test_a_machine_that_is_too_small_is_not_bought(self):
        FakeCloud.ram = 4096
        project = self.new_project()
        self.pay(project)
        self.assertEqual(FakeCloud.made, [])
        self.assertIn("bigger size", ServerProvisionRequest.objects.get(project=project).detail)

    def test_a_message_delivered_twice_and_a_worker_that_died(self):
        project = self.new_project()
        Subscription.objects.filter(project=project).update(status="active")
        with mock.patch.object(provision_server, "delay"), self.captureOnCommitCallbacks(execute=True):
            dedicated.ensure_server(project)
        req = ServerProvisionRequest.objects.get(project=project)
        provision_server(str(req.pk))
        provision_server(str(req.pk))
        self.assertEqual(len(FakeCloud.made), 1)
        other = self.new_project()
        stuck = ServerProvisionRequest.objects.create(account=self.account, project=other, name="stuck", region="eu-central", plan_type="x", status="booting", instance_id="55")
        ServerProvisionRequest.objects.filter(pk=stuck.pk).update(updated_at=timezone.now() - timedelta(hours=2))
        dedicated.check()
        stuck.refresh_from_db()
        self.assertEqual((stuck.status, FakeCloud.removed), ("failed", [55]))

    def test_deleted_while_its_server_was_being_made(self):
        project = self.new_project()
        Subscription.objects.filter(project=project).update(status="active")
        with mock.patch.object(provision_server, "delay"), self.captureOnCommitCallbacks(execute=True):
            dedicated.ensure_server(project)
        project.soft_delete()
        provision_server(str(ServerProvisionRequest.objects.get(project=project).pk))
        self.assertEqual((FakeCloud.removed, self.triggered), ([101], []))

    def test_a_deploy_before_the_server_exists_does_not_run_on_our_own_machine(self):
        from environments import tasks

        project = self.new_project()
        env = project.environments.get(kind="production")
        with mock.patch.object(tasks.run_deployment, "delay") as run:
            made = REAL_TRIGGER(env, commit_sha="a" * 40, triggered_by="manual")
        run.assert_not_called()
        self.assertEqual((made.status, "prepared" in made.log_ref), ("cancelled", True))

    def change(self, provider_status=None):
        self.sub.provider_subscription_id, self.sub.status = "sub_9", provider_status or "active"
        self.sub.save()
        with mock.patch("billing.providers.stripe_provider.StripeProvider.change_subscription_plan") as charge, self.captureOnCommitCallbacks(execute=True):
            res = self.api.patch(f"/api/billing/subscriptions/{self.sub.id}/change-plan/", {"plan_id": str(self.big.id)}, format="json")
        return res, charge

    def test_changing_to_it_pays_first_then_buys_then_moves(self):
        Deployment.objects.create(environment=self.env, git_commit_sha="a" * 40, status="succeeded", triggered_by="manual")
        Server.objects.filter(pk=self.server.pk).update(region="eu")
        res, charge = self.change("past_due")
        self.assertEqual((res.status_code, FakeCloud.made), (409, []))
        with mock.patch("environments.dedicated_migration_tasks.migrate_environment_to_dedicated_server.delay") as move:
            res, charge = self.change()
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(charge.call_args.kwargs["charge_now"])
        self.assertEqual(len(FakeCloud.made), 1)
        move.assert_called_once_with(str(self.env.pk), str(Server.objects.get(provision_request__project=self.project).pk))

    def test_the_checklist_says_what_is_missing(self):
        self.assertIn("Own server in Europe: ready.", dedicated.checklist())
        PlanServerSize.objects.all().delete()
        self.assertTrue(any("no server size for Linode" in line for line in dedicated.checklist()))
        login_as_verified_staff(self.client, self.staff)
        self.assertContains(self.client.get(f"/admin/branding/platformconfig/{self.config.pk}/change/"), "Is it ready?")
        self.assertEqual(self.client.get(f"/admin/billing/plan/{self.big.pk}/change/").status_code, 200)


from environments.tasks import trigger_deployment as REAL_TRIGGER  # noqa: E402

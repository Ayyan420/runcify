from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from billing.models import Plan, PricingRule, Subscription
from billing.tasks import _bill_extra_usage
from infrastructure.models import Server
from projects.models import Project, ProjectMember
from workspaces.models import Workspace


class _ProjectFixtureTestCase(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="Owner Workspace", owner=self.owner)
        self.small_plan = Plan.objects.create(
            name="Starter", stack="any",
            production_cpu=1, production_ram_mb=1024, production_workers=0,
            staging_cpu=1, staging_ram_mb=1024, storage_gb=10,
            included_staging_count=1, backup_retention_daily=7, backup_retention_weekly=4,
            scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000,
        )
        self.big_plan = Plan.objects.create(
            name="Pro", stack="any",
            production_cpu=4, production_ram_mb=8192, production_workers=2,
            staging_cpu=2, staging_ram_mb=2048, storage_gb=50,
            included_staging_count=3, backup_retention_daily=14, backup_retention_weekly=8,
            scheduled_backups_per_day=2, price_monthly_cents=5000, price_annual_cents=50000,
        )
        self.odoo_only_plan = Plan.objects.create(
            name="Odoo Pro", stack="odoo",
            production_cpu=4, production_ram_mb=8192, production_workers=2,
            staging_cpu=2, staging_ram_mb=2048, storage_gb=50,
            included_staging_count=1, backup_retention_daily=14, backup_retention_weekly=8,
            scheduled_backups_per_day=2, price_monthly_cents=6000, price_annual_cents=60000,
        )
        Server.objects.create(
            name="local-test-server", provider="other", region="local", hostname_or_ip="127.0.0.1",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=200, deployment_engine_ref="test-server",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        res = self.client.post(
            "/api/projects/",
            {
                "name": "Node App", "stack": "node", "stack_version": "node-22", "database": "postgres",
                "plan_id": str(self.small_plan.id), "billing_period": "monthly", "start_trial": True,
                "installation_id": "manual-test", "repo_full_name": "example/node-app", "default_branch": "main",
                "staging_branches": ["staging"], "repo_source": "imported",
                "runtime_config": {"start_command": "npm run start", "app_port": 3000, "health_check_path": "/"},
            },
            format="json",
        )
        assert res.status_code == 201, res.data
        self.project = Project.objects.get(id=res.data["id"])
        self.subscription = self.project.subscription


class ChangePlanTests(_ProjectFixtureTestCase):
    def test_trialing_subscription_must_pay_before_plan_changes(self):
        """
        A subscription that's never been billed must not get a plan
        change for free -- the request stages pending_plan and hands back
        a checkout URL, but Subscription.plan does NOT change yet.
        """
        self.big_plan.stripe_price_monthly_id = "price_big_monthly"
        self.big_plan.save(update_fields=["stripe_price_monthly_id"])

        with patch("billing.views.get_provider") as mock_get_provider:
            mock_provider = mock_get_provider.return_value
            mock_provider.create_checkout_session.return_value = Mock(
                checkout_url="https://checkout.stripe.com/test", provider_session_id="cs_test_123"
            )
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.big_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        body = res.json()
        self.assertFalse(body["changed"])
        self.assertTrue(body["checkout_required"])
        self.assertEqual(body["checkout_url"], "https://checkout.stripe.com/test")

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.small_plan.id)  # unchanged
        self.assertEqual(self.subscription.pending_plan_id, self.big_plan.id)

    def test_pending_plan_only_applies_once_checkout_completes(self):
        """End-to-end: request change-plan (stages pending_plan), then
        simulate the provider's checkout_completed webhook and confirm
        that's what actually flips Subscription.plan."""
        from billing.providers.base import ProviderEvent
        from billing.webhooks import PaymentWebhookView

        with patch("billing.views.get_provider") as mock_get_provider:
            mock_provider = mock_get_provider.return_value
            mock_provider.create_checkout_session.return_value = Mock(
                checkout_url="https://checkout.stripe.com/test", provider_session_id="cs_test_123"
            )
            self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.big_plan.id)},
                format="json",
            )

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.small_plan.id)  # still unchanged

        event = ProviderEvent(
            event_id="evt_1", event_type="checkout_completed",
            provider_subscription_id="sub_new_123", raw={},
            client_reference_id=str(self.subscription.id), provider_customer_id="cus_new_123",
        )
        PaymentWebhookView()._on_checkout_completed(self.subscription, event)

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.big_plan.id)
        self.assertIsNone(self.subscription.pending_plan_id)
        self.assertEqual(self.subscription.status, "active")

    def test_webhook_finds_subscription_by_client_reference_id_on_first_checkout(self):
        """The very first checkout_completed for a subscription can't match
        by provider_subscription_id (it's still empty locally) -- the view
        must fall back to client_reference_id and backfill the id."""
        with patch("stripe.Webhook.construct_event") as mock_construct:
            # A real Stripe SDK response object, not a plain dict -- see
            # _FakeStripeObject's docstring below for why that distinction
            # is exactly what this test guards against regressing.
            mock_construct.return_value = {
                "id": "evt_1",
                "type": "checkout.session.completed",
                "data": {"object": _FakeStripeObject({
                    "id": "cs_test_123", "subscription": "sub_new_123",
                    "customer": "cus_new_123", "client_reference_id": str(self.subscription.id),
                })},
            }
            res = self.client.post(
                "/api/webhooks/stripe/", data=b"{}", content_type="application/json",
                HTTP_STRIPE_SIGNATURE="test",
            )

        self.assertEqual(res.status_code, 200, res.content)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.provider_subscription_id, "sub_new_123")
        self.assertEqual(self.subscription.provider_customer_id, "cus_new_123")
        self.assertEqual(self.subscription.status, "active")

    def test_cannot_switch_to_a_plan_scoped_to_a_different_stack(self):
        res = self.client.patch(
            f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
            {"plan_id": str(self.odoo_only_plan.id)},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "stack_mismatch")

    def test_developer_cannot_change_plan(self):
        # Subscription.objects.for_user() (billing/models.py's
        # SubscriptionQuerySet, same WorkspaceScopedQuerySet.for_user()
        # SubscriptionCheckoutView already relies on) only resolves
        # subscriptions for the *workspace owner* -- a project member who
        # isn't the workspace owner can't reach the object at all, so this
        # 404s before the owner/admin role check ever runs. Pre-existing
        # billing-visibility behavior, not something this endpoint changes.
        developer = get_user_model().objects.create_user("dev@example.com", "password12345")
        ProjectMember.objects.create(project=self.project, user=developer, role="developer")
        client = APIClient()
        client.force_authenticate(developer)

        res = client.patch(
            f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
            {"plan_id": str(self.big_plan.id)},
            format="json",
        )
        self.assertEqual(res.status_code, 404)

    def test_live_subscription_goes_through_the_payment_provider(self):
        self.subscription.status = "active"
        self.subscription.provider_subscription_id = "sub_live_123"
        self.subscription.provider_customer_id = "cus_live_123"
        self.subscription.save(update_fields=["status", "provider_subscription_id", "provider_customer_id"])

        with patch("billing.views.get_provider") as mock_get_provider:
            mock_provider = mock_get_provider.return_value
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.big_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        mock_provider.change_subscription_plan.assert_called_once()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.big_plan.id)

    def test_live_plan_change_redeploys_so_the_new_specs_actually_apply(self):
        """
        Swapping Subscription.plan alone changes nothing about the running
        container -- deployment_engine/coolify_engine.py's _memory_limit/
        _cpu_limit only read the plan fresh at deploy time. Without a real
        redeploy triggered here, a customer who pays for more RAM/CPU
        keeps their old container specs until some unrelated future
        deploy happens to occur.
        """
        self.subscription.status = "active"
        self.subscription.provider_subscription_id = "sub_live_789"
        self.subscription.provider_customer_id = "cus_live_789"
        self.subscription.save(update_fields=["status", "provider_subscription_id", "provider_customer_id"])

        with patch("billing.views.get_provider"), patch("environments.tasks.run_deployment") as mock_run_deployment:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.big_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(mock_run_deployment.delay.called)


class LiveBilledChangePlanCapacityTests(_ProjectFixtureTestCase):
    """
    SubscriptionChangePlanView used to swap plans and redeploy with zero
    capacity checking of any kind -- unlike SubscriptionAddOnView (which
    already checked RAM, added here for storage too), a live-billed
    customer could upgrade to a plan needing more RAM/storage than the
    shared server they're already on actually has free, or downgrade to
    a plan with less storage than they're already using, with nothing
    stopping either case.
    """

    def setUp(self):
        super().setUp()
        self.subscription.status = "active"
        self.subscription.provider_subscription_id = "sub_live_planswitch"
        self.subscription.save(update_fields=["status", "provider_subscription_id"])

    def _patch_provider(self):
        return patch("billing.views.get_provider")

    def test_upgrade_blocked_when_server_lacks_free_ram(self):
        server = self.project.environments.get(kind="production").server
        server.total_ram_mb = self.small_plan.production_ram_mb + self.small_plan.staging_ram_mb
        server.save(update_fields=["total_ram_mb"])

        with self._patch_provider() as mock_get_provider:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.big_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "insufficient_capacity")
        mock_get_provider.return_value.change_subscription_plan.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.small_plan.id)

    def test_upgrade_blocked_when_server_lacks_free_disk(self):
        server = self.project.environments.get(kind="production").server
        server.total_disk_gb = self.small_plan.storage_gb + self.small_plan.storage_gb
        server.save(update_fields=["total_disk_gb"])

        with self._patch_provider() as mock_get_provider:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.big_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "insufficient_capacity")
        mock_get_provider.return_value.change_subscription_plan.assert_not_called()

    def test_upgrade_with_enough_capacity_succeeds(self):
        with self._patch_provider() as mock_get_provider, patch("environments.tasks.run_deployment"):
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.big_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.json()["changed"])
        mock_get_provider.return_value.change_subscription_plan.assert_called_once()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.big_plan.id)

    def test_downgrade_blocked_when_current_usage_exceeds_new_plans_storage(self):
        # self.subscription is currently on big_plan-equivalent usage --
        # switch it there first, then attempt to downgrade back down.
        self.subscription.plan = self.big_plan
        self.subscription.save(update_fields=["plan"])
        production = self.project.environments.get(kind="production")

        with self._patch_provider() as mock_get_provider, \
             patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=self.small_plan.storage_gb + 5)
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.small_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "downgrade_below_usage")
        mock_get_provider.return_value.change_subscription_plan.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.big_plan.id)

    def test_downgrade_within_usage_succeeds(self):
        self.subscription.plan = self.big_plan
        self.subscription.save(update_fields=["plan"])

        with self._patch_provider() as mock_get_provider, \
             patch("deployment_engine.adapter.get_engine") as mock_get_engine, \
             patch("environments.tasks.run_deployment"):
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=2)
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.small_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.small_plan.id)

    def test_downgrade_blocked_when_usage_cannot_be_verified(self):
        self.subscription.plan = self.big_plan
        self.subscription.save(update_fields=["plan"])

        with self._patch_provider() as mock_get_provider, \
             patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.side_effect = RuntimeError("Prometheus unreachable")
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.small_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.json()["error"]["code"], "usage_unavailable")
        mock_get_provider.return_value.change_subscription_plan.assert_not_called()


class DedicatedServerUpgradeTests(_ProjectFixtureTestCase):
    """
    SubscriptionChangePlanView used to change nothing about where a
    project's environments actually ran when a plan upgrade newly required
    a dedicated server -- deployment_engine/placement.py only ever
    consulted dedicated-server assignment at first deploy. Now it either
    blocks (no dedicated server registered yet) or hands off to
    environments/dedicated_migration_tasks.py per environment.
    """

    def setUp(self):
        super().setUp()
        self.dedicated_plan = Plan.objects.create(
            name="Enterprise Dedicated", stack="any", requires_dedicated_server=True,
            production_cpu=4, production_ram_mb=8192, production_workers=2,
            staging_cpu=2, staging_ram_mb=2048, storage_gb=50,
            included_staging_count=3, backup_retention_daily=14, backup_retention_weekly=8,
            scheduled_backups_per_day=2, price_monthly_cents=20000, price_annual_cents=200000,
        )
        self.subscription.status = "active"
        self.subscription.provider_subscription_id = "sub_live_dedicated"
        self.subscription.save(update_fields=["status", "provider_subscription_id"])

    def test_blocked_when_no_dedicated_server_is_registered(self):
        with patch("billing.views.get_provider") as mock_get_provider:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.dedicated_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "no_dedicated_server")
        mock_get_provider.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.small_plan.id)

    def test_upgrade_with_a_registered_dedicated_server_triggers_migration_per_environment(self):
        dedicated_server = Server.objects.create(
            name="dedicated-1", provider="other", region="local", hostname_or_ip="127.0.0.9",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=200, deployment_engine_ref="dedicated-1",
            is_dedicated=True, dedicated_to_workspace=self.workspace,
        )
        env_count = self.project.environments.exclude(status="deleting").count()

        with patch("billing.views.get_provider") as mock_get_provider, \
             patch("environments.dedicated_migration_tasks.migrate_environment_to_dedicated_server.delay") as mock_migrate, \
             patch("billing.tasks.redeploy_project_environments") as mock_redeploy:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.dedicated_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        mock_get_provider.return_value.change_subscription_plan.assert_called_once()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan_id, self.dedicated_plan.id)

        self.assertEqual(mock_migrate.call_count, env_count)
        called_server_ids = {call.args[1] for call in mock_migrate.call_args_list}
        self.assertEqual(called_server_ids, {dedicated_server.id})
        # The normal resource-limit redeploy path must NOT also run --
        # migration is a real infrastructure move, not just a redeploy in place.
        mock_redeploy.assert_not_called()

    def test_already_on_the_dedicated_server_does_not_re_trigger_migration(self):
        dedicated_server = Server.objects.create(
            name="dedicated-1", provider="other", region="local", hostname_or_ip="127.0.0.9",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=200, deployment_engine_ref="dedicated-1",
            is_dedicated=True, dedicated_to_workspace=self.workspace,
        )
        self.project.environments.update(server=dedicated_server)

        with patch("billing.views.get_provider") as mock_get_provider, \
             patch("environments.dedicated_migration_tasks.migrate_environment_to_dedicated_server.delay") as mock_migrate, \
             patch("environments.tasks.run_deployment") as mock_run_deployment:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/change-plan/",
                {"plan_id": str(self.dedicated_plan.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        mock_migrate.assert_not_called()


class AddOnUpdateTests(_ProjectFixtureTestCase):
    """
    Before SubscriptionAddOnView existed, extra_ram_gb/extra_storage_gb
    were real, billed fields (billing/tasks.py's nightly overage billing
    already charges for whatever's in them) that no customer-facing path
    could ever set -- only a Django Admin hand-edit could, and even then
    the real container never received the extra RAM until this session's
    _memory_limit() fix. This also covers the plan-ceiling gate, the real
    server-capacity check, and charging immediately rather than waiting
    for the nightly job (which a buy-then-instantly-downgrade could dodge).
    """

    def setUp(self):
        super().setUp()
        PricingRule.objects.create(resource_type="ram_gb", stack="", unit_price_monthly_cents=400, unit_price_annual_cents=4000)
        PricingRule.objects.create(resource_type="storage_gb", stack="", unit_price_monthly_cents=100, unit_price_annual_cents=1000)
        self.small_plan.max_extra_ram_gb = 4
        self.small_plan.max_extra_storage_gb = 50
        self.small_plan.save(update_fields=["max_extra_ram_gb", "max_extra_storage_gb"])
        self.subscription.status = "active"
        self.subscription.provider_subscription_id = "sub_live_addons"
        self.subscription.save(update_fields=["status", "provider_subscription_id"])

    def test_owner_can_add_extra_ram_pays_immediately_and_it_redeploys(self):
        with patch("billing.views.get_provider") as mock_get_provider, \
             patch("environments.tasks.run_deployment") as mock_run_deployment:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
                {"extra_ram_gb": 2, "extra_storage_gb": 0},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["extra_ram_gb"], 2)
        self.assertEqual(res.data["extra_ram_gb_monthly_cents"], 800)
        self.assertEqual(res.data["charged_cents"], 800)  # 2GB * 400 cents/GB, charged now
        mock_get_provider.return_value.charge_addon_now.assert_called_once()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_ram_gb, 2)
        self.assertIsNotNone(self.subscription.extra_usage_billed_through)
        self.assertTrue(mock_run_deployment.delay.called)

    def test_a_failed_charge_does_not_apply_the_increase(self):
        with patch("billing.views.get_provider") as mock_get_provider:
            mock_get_provider.return_value.charge_addon_now.side_effect = RuntimeError("card declined")
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
                {"extra_ram_gb": 2, "extra_storage_gb": 0},
                format="json",
            )

        self.assertEqual(res.status_code, 402)
        self.assertEqual(res.json()["error"]["code"], "payment_failed")
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_ram_gb, 0)

    def test_downgrading_extra_ram_is_free_and_immediate(self):
        self.subscription.extra_ram_gb = 2
        self.subscription.save(update_fields=["extra_ram_gb"])

        with patch("billing.views.get_provider") as mock_get_provider, \
             patch("environments.tasks.run_deployment") as mock_run_deployment:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
                {"extra_ram_gb": 0, "extra_storage_gb": 0},
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["charged_cents"], 0)
        mock_get_provider.return_value.charge_addon_now.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_ram_gb, 0)
        self.assertTrue(mock_run_deployment.delay.called)  # still redeploys to actually shrink the limit

    def test_cannot_exceed_the_plans_extra_ram_ceiling(self):
        res = self.client.patch(
            f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
            {"extra_ram_gb": 10, "extra_storage_gb": 0},
            format="json",
        )

        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "exceeds_plan_ceiling")
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_ram_gb, 0)

    def test_plan_that_does_not_offer_extra_ram_at_all_is_rejected(self):
        self.small_plan.max_extra_ram_gb = 0
        self.small_plan.save(update_fields=["max_extra_ram_gb"])

        res = self.client.patch(
            f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
            {"extra_ram_gb": 1, "extra_storage_gb": 0},
            format="json",
        )

        self.assertEqual(res.status_code, 400)
        self.assertIn("upgrade your plan", res.json()["error"]["message"].lower())

    def test_insufficient_server_capacity_blocks_before_any_charge(self):
        # Fill the test server up so there's no room left for the increase.
        server = self.project.environments.get(kind="production").server
        server.total_ram_mb = self.small_plan.production_ram_mb + self.small_plan.staging_ram_mb
        server.save(update_fields=["total_ram_mb"])

        with patch("billing.views.get_provider") as mock_get_provider:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
                {"extra_ram_gb": 2, "extra_storage_gb": 0},
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "insufficient_capacity")
        mock_get_provider.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_ram_gb, 0)

    def test_insufficient_storage_capacity_blocks_before_any_charge(self):
        # Fill the test server's disk up so there's no room left for the increase.
        server = self.project.environments.get(kind="production").server
        server.total_disk_gb = self.small_plan.storage_gb + self.small_plan.storage_gb  # production + staging, no slack
        server.save(update_fields=["total_disk_gb"])

        with patch("billing.views.get_provider") as mock_get_provider:
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
                {"extra_ram_gb": 0, "extra_storage_gb": 5},
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "insufficient_capacity")
        mock_get_provider.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_storage_gb, 0)

    def test_storage_downgrade_below_current_usage_is_blocked(self):
        self.subscription.extra_storage_gb = 20
        self.subscription.save(update_fields=["extra_storage_gb"])
        production = self.project.environments.get(kind="production")

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=25)
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
                {"extra_ram_gb": 0, "extra_storage_gb": 5},  # 10 (plan) + 5 = 15GB, but 25GB already used
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "downgrade_below_usage")
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_storage_gb, 20)  # unchanged

    def test_storage_downgrade_within_current_usage_succeeds(self):
        self.subscription.extra_storage_gb = 20
        self.subscription.save(update_fields=["extra_storage_gb"])

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=3)
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
                {"extra_ram_gb": 0, "extra_storage_gb": 5},  # 10 + 5 = 15GB, only 3GB used
                format="json",
            )

        self.assertEqual(res.status_code, 200, res.data)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_storage_gb, 5)

    def test_storage_downgrade_blocked_when_usage_cannot_be_verified(self):
        self.subscription.extra_storage_gb = 20
        self.subscription.save(update_fields=["extra_storage_gb"])

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.side_effect = RuntimeError("Prometheus unreachable")
            res = self.client.patch(
                f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
                {"extra_ram_gb": 0, "extra_storage_gb": 5},
                format="json",
            )

        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.json()["error"]["code"], "usage_unavailable")
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.extra_storage_gb, 20)  # unchanged

    def test_cannot_add_addons_before_completing_checkout(self):
        self.subscription.status = "trialing"
        self.subscription.provider_subscription_id = ""
        self.subscription.save(update_fields=["status", "provider_subscription_id"])

        res = self.client.patch(
            f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
            {"extra_ram_gb": 2, "extra_storage_gb": 0},
            format="json",
        )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "not_live_billed")

    def test_developer_cannot_change_addons(self):
        # Same pre-existing billing-visibility behavior as
        # test_developer_cannot_change_plan above: Subscription.objects.
        # for_user() only resolves subscriptions for the workspace owner,
        # so a non-owner project member 404s before the role check runs.
        from projects.models import ProjectMember

        developer = get_user_model().objects.create_user("dev@example.com", "password12345")
        ProjectMember.objects.create(project=self.project, user=developer, role="developer")
        client = APIClient()
        client.force_authenticate(developer)

        res = client.patch(
            f"/api/billing/subscriptions/{self.subscription.id}/add-ons/",
            {"extra_ram_gb": 2, "extra_storage_gb": 0},
            format="json",
        )

        self.assertEqual(res.status_code, 404)


class ExtraUsageBillingTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        PricingRule.objects.create(
            resource_type="staging_environment", stack="", unit_price_monthly_cents=500, unit_price_annual_cents=5000,
        )
        self.subscription.status = "active"
        self.subscription.provider_subscription_id = "sub_live_123"
        self.subscription.provider_customer_id = "cus_live_123"
        self.subscription.extra_staging_count = 2
        self.subscription.save(
            update_fields=["status", "provider_subscription_id", "provider_customer_id", "extra_staging_count"]
        )

    def test_bills_once_for_extra_usage(self):
        with patch("billing.tasks.get_provider") as mock_get_provider:
            mock_provider = mock_get_provider.return_value
            _bill_extra_usage()

        mock_provider.create_addon_invoice_item.assert_called_once()
        _, kwargs = mock_provider.create_addon_invoice_item.call_args
        self.assertEqual(kwargs["amount_cents"], 1000)  # 2 * 500 cents
        self.subscription.refresh_from_db()
        self.assertIsNotNone(self.subscription.extra_usage_billed_through)

    def test_does_not_bill_twice_without_a_new_period(self):
        with patch("billing.tasks.get_provider") as mock_get_provider:
            mock_provider = mock_get_provider.return_value
            _bill_extra_usage()
            _bill_extra_usage()

        mock_provider.create_addon_invoice_item.assert_called_once()

    def test_bills_again_once_a_new_period_starts(self):
        with patch("billing.tasks.get_provider") as mock_get_provider:
            mock_provider = mock_get_provider.return_value
            _bill_extra_usage()

            self.subscription.current_period_end = timezone.now() + timezone.timedelta(days=30)
            self.subscription.save(update_fields=["current_period_end"])
            _bill_extra_usage()

        self.assertEqual(mock_provider.create_addon_invoice_item.call_count, 2)

    def test_no_overage_means_no_billing_call(self):
        self.subscription.extra_staging_count = 0
        self.subscription.save(update_fields=["extra_staging_count"])

        with patch("billing.tasks.get_provider") as mock_get_provider:
            _bill_extra_usage()

        mock_get_provider.assert_not_called()


class OverageBillingCurrencyTests(TestCase):
    """
    billing/providers/stripe_provider.py's create_addon_invoice_item() had
    a hardcoded currency="usd" -- an operator billing in EUR (say) still
    got a real USD overage invoice item regardless of PlatformConfig.
    """

    def test_addon_invoice_uses_the_configured_platform_currency(self):
        from branding.models import PlatformConfig
        from billing.providers.stripe_provider import StripeProvider

        PlatformConfig.objects.create(currency_code="EUR")

        with patch("billing.providers.stripe_provider.stripe.InvoiceItem.create") as mock_create:
            StripeProvider().create_addon_invoice_item(
                Mock(provider_customer_id="cus_1", provider_subscription_id="sub_1"),
                description="Extra staging",
                amount_cents=500,
            )

        self.assertEqual(mock_create.call_args.kwargs["currency"], "eur")

    def test_defaults_to_usd_with_no_platform_config_row(self):
        from billing.providers.stripe_provider import StripeProvider

        with patch("billing.providers.stripe_provider.stripe.InvoiceItem.create") as mock_create:
            StripeProvider().create_addon_invoice_item(
                Mock(provider_customer_id="cus_1", provider_subscription_id="sub_1"),
                description="Extra staging",
                amount_cents=500,
            )

        self.assertEqual(mock_create.call_args.kwargs["currency"], "usd")


class PastDueEscalationTests(_ProjectFixtureTestCase):
    """
    billing/tasks.py's _escalate_past_due(): before this existed, a
    subscription that went "past_due" never moved anywhere else --
    SUSPENDED_GRACE_PERIOD was defined and never referenced. A customer
    whose card failed kept full access forever.
    """

    def setUp(self):
        super().setUp()
        self.subscription.status = "past_due"
        self.subscription.past_due_at = timezone.now() - timezone.timedelta(days=8)
        self.subscription.save(update_fields=["status", "past_due_at"])

    def test_past_due_over_a_week_escalates_to_grace(self):
        from billing.tasks import _escalate_past_due

        _escalate_past_due()

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, "grace")

    def test_past_due_under_a_week_does_not_escalate_yet(self):
        from billing.tasks import _escalate_past_due

        self.subscription.past_due_at = timezone.now() - timezone.timedelta(days=2)
        self.subscription.save(update_fields=["past_due_at"])

        _escalate_past_due()

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, "past_due")

    def test_grace_over_two_weeks_suspends_and_stops_environments(self):
        from billing.tasks import _escalate_past_due

        self.subscription.status = "grace"
        self.subscription.past_due_at = timezone.now() - timezone.timedelta(days=15)
        self.subscription.save(update_fields=["status", "past_due_at"])

        with patch("billing.tasks.get_engine") as mock_get_engine:
            _escalate_past_due()

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, "suspended")
        self.assertTrue(mock_get_engine.return_value.stop.called)
        for env in self.project.environments.all():
            env.refresh_from_db()
            self.assertEqual(env.status, "stopped")

    def test_a_payment_that_lands_during_the_run_wins_the_race(self):
        """A late payment recovering the subscription mid-loop (a real
        webhook could land concurrently) must not be clobbered."""
        from billing.tasks import _escalate_past_due

        real_refresh = Subscription.refresh_from_db

        def fake_refresh(sub, *args, **kwargs):
            real_refresh(sub, *args, **kwargs)
            Subscription.objects.filter(id=sub.id).update(status="active")
            sub.status = "active"

        with patch.object(Subscription, "refresh_from_db", fake_refresh):
            _escalate_past_due()

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, "active")

    def test_payment_recovery_resumes_a_suspended_subscriptions_environments(self):
        from billing.webhooks import PaymentWebhookView
        from billing.providers.base import ProviderEvent

        self.subscription.status = "suspended"
        self.subscription.provider_subscription_id = "sub_live_456"
        self.subscription.save(update_fields=["status", "provider_subscription_id"])
        for env in self.project.environments.all():
            env.status = "stopped"
            env.save(update_fields=["status"])

        event = ProviderEvent(
            event_id="evt_recover1", event_type="invoice_paid",
            provider_subscription_id="sub_live_456", raw={}, amount_cents=1000,
        )
        with patch("environments.tasks.run_deployment") as mock_run_deployment, self.captureOnCommitCallbacks(execute=True):
            PaymentWebhookView()._on_invoice_paid(self.subscription, event)

        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, "active")
        self.assertIsNone(self.subscription.past_due_at)
        self.assertTrue(mock_run_deployment.delay.called)


class _FakeStripeObject:
    """
    Stands in for a real Stripe SDK response object -- unlike a dict, it
    has no .get() method. This is exactly what broke webhook parsing
    against a real Stripe account (found via live testing, invisible to
    every other test here because they all mock the whole provider/use
    plain dicts): stripe-python's StripeObject only looks dict-like via []
    and attribute access, calling .get() on one raises AttributeError
    ("'get' is a dict method, but a Customer is not a dict"). Fixed by
    stripe_provider.py's verify_webhook calling .to_dict() first.
    """

    def __init__(self, data):
        self._data = data

    def __getitem__(self, key):
        return self._data[key]

    def to_dict(self):
        return dict(self._data)


class StripeWebhookRealObjectParsingTests(TestCase):
    def test_verify_webhook_handles_real_stripe_sdk_objects_not_just_dicts(self):
        from billing.providers.stripe_provider import StripeProvider

        fake_event = {
            "id": "evt_test_123",
            "type": "checkout.session.completed",
            "data": {
                "object": _FakeStripeObject({
                    "id": "cs_test_123",
                    "subscription": "sub_test_123",
                    "customer": "cus_test_123",
                    "client_reference_id": "sub-local-id",
                    "amount_total": 2400,
                })
            },
        }
        with patch("stripe.Webhook.construct_event", return_value=fake_event):
            provider = StripeProvider.__new__(StripeProvider)  # skip __init__'s stripe.api_key assignment
            event = provider.verify_webhook(b"{}", {"Stripe-Signature": "test"})

        self.assertEqual(event.event_type, "checkout_completed")
        self.assertEqual(event.provider_subscription_id, "sub_test_123")
        self.assertEqual(event.amount_cents, 2400)
        self.assertEqual(event.client_reference_id, "sub-local-id")
        self.assertEqual(event.provider_customer_id, "cus_test_123")


class InvoicePdfTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        from billing.models import Invoice

        self.paid = Invoice.objects.create(subscription=self.subscription, amount_cents=1000, status="paid")
        self.failed = Invoice.objects.create(subscription=self.subscription, amount_cents=1000, status="failed")

    def test_owner_downloads_a_real_pdf(self):
        res = self.client.get(f"/api/billing/invoices/{self.paid.id}/pdf/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/pdf")
        self.assertTrue(res.content.startswith(b"%PDF"))
        self.assertIn(b"invoice-INV-", res["Content-Disposition"].encode())

    def test_receipt_only_for_paid_invoice(self):
        self.assertEqual(self.client.get(f"/api/billing/invoices/{self.paid.id}/receipt/").status_code, 200)
        self.assertEqual(self.client.get(f"/api/billing/invoices/{self.failed.id}/receipt/").status_code, 409)

    def test_another_customers_invoice_is_not_found(self):
        stranger = get_user_model().objects.create_user("stranger@example.com", "password12345")
        Workspace.objects.create(name="Other", owner=stranger)
        other = APIClient()
        other.force_authenticate(stranger)
        self.assertEqual(other.get(f"/api/billing/invoices/{self.paid.id}/pdf/").status_code, 404)
        self.assertEqual(other.get(f"/api/billing/invoices/{self.paid.id}/receipt/").status_code, 404)

    def test_listing_carries_the_invoice_number(self):
        res = self.client.get("/api/billing/invoices/")
        self.assertTrue(res.json()["results"][0]["number"].startswith("INV-"))


class ProjectCloneTests(_ProjectFixtureTestCase):
    def test_clone_copies_settings_but_starts_fresh(self):
        res = self.client.post(f"/api/projects/{self.project.id}/clone/", {"name": "Node App 2"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        clone = Project.objects.get(id=res.data["id"])
        self.assertEqual((clone.name, clone.stack, clone.database), ("Node App 2", "node", "postgres"))
        self.assertNotEqual(clone.id, self.project.id)
        self.assertEqual(clone.subscription.plan_id, self.project.subscription.plan_id)
        self.assertEqual(clone.runtime_config.start_command, "npm run start")
        self.assertEqual(clone.github_installation.repo_full_name, "example/node-app")
        self.assertTrue(clone.environments.filter(kind="production").exists())

    def test_default_name_and_no_secret_inheritance(self):
        from environments.models import Secret

        Secret.objects.create(environment=self.project.environments.get(kind="production"), key="API_KEY", value="s3cret")
        res = self.client.post(f"/api/projects/{self.project.id}/clone/", {}, format="json")
        self.assertEqual(res.data["name"], "Node App copy")
        self.assertFalse(Secret.objects.filter(environment__project_id=res.data["id"]).exists())

    def test_only_owner_or_admin_may_clone_and_strangers_get_404(self):
        dev = get_user_model().objects.create_user("dev@example.com", "password12345")
        ProjectMember.objects.create(project=self.project, user=dev, role="developer")
        c = APIClient(); c.force_authenticate(dev)
        self.assertEqual(c.post(f"/api/projects/{self.project.id}/clone/", {}, format="json").status_code, 403)
        stranger = get_user_model().objects.create_user("x@example.com", "password12345")
        c.force_authenticate(stranger)
        self.assertEqual(c.post(f"/api/projects/{self.project.id}/clone/", {}, format="json").status_code, 404)


class ManualPaymentTests(_ProjectFixtureTestCase):
    PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

    def setUp(self):
        super().setUp()
        import shutil
        from django.test import override_settings
        from billing.models import ManualPaymentMethod

        self._tmp = "/tmp/runcify-private-test"
        self._ov = override_settings(PRIVATE_MEDIA_ROOT=self._tmp)
        self._ov.enable()
        self.addCleanup(self._ov.disable)
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.method = ManualPaymentMethod.objects.create(title="Bank", instructions="Acct 123, ref = project name")
        self.staff = get_user_model().objects.create_user("staff@example.com", "password12345", is_staff=True)

    def _submit(self, data=None, name="r.png", content=None, **kw):
        from django.core.files.uploadedfile import SimpleUploadedFile

        body = {"method": str(self.method.id), "months": 3, "reference": "TX1", "receipt": SimpleUploadedFile(name, content or self.PNG)}
        body.update(data or {})
        return self.client.post(f"/api/billing/subscriptions/{self.subscription.id}/manual-payment/", body, format="multipart")

    def test_submit_quotes_by_months_and_lists(self):
        res = self._submit()
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["amount_cents"], self.small_plan.price_monthly_cents * 3)
        self.assertEqual(len(self.client.get("/api/billing/manual/payments/").json()), 1)

    def test_receipt_is_judged_by_content_not_name(self):
        self.assertEqual(self._submit(name="x.png", content=b"<html>not an image</html>").status_code, 400)
        self.assertEqual(self._submit(name="x.exe", content=self.PNG).status_code, 201)

    def test_one_pending_at_a_time_and_cancel(self):
        pid = self._submit().json()["id"]
        self.assertEqual(self._submit().status_code, 409)
        self.assertEqual(self.client.post(f"/api/billing/manual/payments/{pid}/cancel/").json()["status"], "cancelled")
        self.assertEqual(self._submit().status_code, 201)

    def test_approval_activates_extends_and_invoices(self):
        from billing import manual
        from billing.models import Invoice, ManualPayment

        payment = ManualPayment.objects.get(pk=self._submit().json()["id"])
        manual.approve(payment, self.staff)
        self.subscription.refresh_from_db()
        self.assertEqual((self.subscription.status, self.subscription.payment_provider), ("active", "manual"))
        self.assertGreater((self.subscription.current_period_end - timezone.now()).days, 85)
        self.assertTrue(Invoice.objects.filter(provider_invoice_id=f"manual:{payment.id}", status="paid").exists())
        with self.assertRaises(manual.ManualPaymentError):
            manual.approve(payment, self.staff)  # cannot be approved twice

    def test_renewal_stacks_on_remaining_time(self):
        from billing import manual
        from billing.models import ManualPayment

        manual.approve(ManualPayment.objects.get(pk=self._submit({"months": 1}).json()["id"]), self.staff)
        first_end = Subscription.objects.get(pk=self.subscription.pk).current_period_end
        manual.approve(ManualPayment.objects.get(pk=self._submit({"months": 1}).json()["id"]), self.staff)
        self.assertEqual((Subscription.objects.get(pk=self.subscription.pk).current_period_end - first_end).days, 30)

    def test_card_subscriptions_cannot_use_bank_transfer(self):
        Subscription.objects.filter(pk=self.subscription.pk).update(provider_subscription_id="sub_live")
        self.assertEqual(self._submit().status_code, 409)

    def test_ended_period_moves_to_past_due_and_strangers_cannot_see_receipts(self):
        from billing import manual
        from billing.models import ManualPayment

        payment = ManualPayment.objects.get(pk=self._submit({"months": 1}).json()["id"])
        manual.approve(payment, self.staff)
        Subscription.objects.filter(pk=self.subscription.pk).update(current_period_end=timezone.now() - timezone.timedelta(minutes=1) if hasattr(timezone, "timedelta") else timezone.now())
        manual.run_manual_lifecycle()
        self.assertEqual(Subscription.objects.get(pk=self.subscription.pk).status, "past_due")
        other = APIClient(); other.force_authenticate(get_user_model().objects.create_user("n@example.com", "password12345"))
        self.assertEqual(other.get(f"/api/billing/manual/payments/{payment.id}/receipt/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/billing/manual/payments/{payment.id}/receipt/").status_code, 200)

    def test_reject_records_the_reason(self):
        from billing import manual
        from billing.models import ManualPayment

        payment = ManualPayment.objects.get(pk=self._submit().json()["id"])
        manual.reject(payment, self.staff, "Amount does not match")
        mine = self.client.get("/api/billing/manual/payments/").json()[0]
        self.assertEqual((mine["status"], mine["reviewer_note"]), ("rejected", "Amount does not match"))


class MoneyRecordsAreNotDeletableTests(TestCase):
    def test_staff_cannot_delete_invoices_or_manual_payments_from_the_admin(self):
        from django.contrib import admin as dj_admin
        from django.test import RequestFactory

        from billing.models import Invoice, ManualPayment

        request = RequestFactory().get("/admin/")
        request.user = get_user_model().objects.create_superuser(email="root@example.com", password="x-Pass-12345")
        for model in (Invoice, ManualPayment):
            self.assertFalse(dj_admin.site._registry[model].has_delete_permission(request), model.__name__)


class ReceiptServingSafetyTests(_ProjectFixtureTestCase):
    """A customer chooses the receipt's file name; it must never decide how the browser treats it."""

    def setUp(self):
        super().setUp()
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings

        from billing.models import ManualPayment, ManualPaymentMethod

        self._ov = override_settings(PRIVATE_MEDIA_ROOT="/tmp/runcify-private-test2")
        self._ov.enable()
        self.addCleanup(self._ov.disable)
        method = ManualPaymentMethod.objects.create(title="Bank", instructions="x")
        self.sub = self.project.subscription
        self.payment = ManualPayment.objects.create(
            subscription=self.sub, method=method, submitted_by=self.project.workspace.owner, months=1, amount_cents=100, reference="r",
            receipt=SimpleUploadedFile("evil.html", b"\xff\xd8\xff<script>alert(1)</script>"),
        )

    def test_stored_name_is_random_and_has_no_customer_extension(self):
        self.assertNotIn("evil", self.payment.receipt.name)
        self.assertFalse(self.payment.receipt.name.endswith(".html"))

    def test_served_as_the_type_in_its_bytes_with_a_sandbox_not_as_html(self):
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(self.project.workspace.owner)
        res = client.get(f"/api/billing/manual/payments/{self.payment.id}/receipt/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "image/jpeg")
        self.assertEqual(res["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", res["Content-Security-Policy"])
        self.assertIn('filename="receipt.jpg"', res["Content-Disposition"])

    def test_unrecognised_bytes_are_only_ever_a_download(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from core.files import private_file_response

        self.payment.receipt.save("x", SimpleUploadedFile("x", b"<html><script>1</script></html>"))
        res = private_file_response(self.payment.receipt, "receipt")
        self.assertEqual(res["Content-Type"], "application/octet-stream")
        self.assertTrue(res["Content-Disposition"].startswith("attachment"))

    def test_a_bank_transfer_cannot_be_approved_once_the_project_is_on_a_card(self):
        from billing import manual

        self.sub.provider_subscription_id = "sub_live"
        self.sub.save(update_fields=["provider_subscription_id"])
        with self.assertRaises(manual.ManualPaymentError):
            manual.approve(self.payment, self.project.workspace.owner)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")

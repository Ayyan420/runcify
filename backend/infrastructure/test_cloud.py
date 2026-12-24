import tempfile
from pathlib import Path
from unittest import addModuleCleanup
from unittest.mock import Mock, patch

from django.test import TestCase, override_settings

from infrastructure import cloud
from infrastructure.models import CloudProviderAccount, IntegrationCredential, Server, ServerProvisionRequest


def setUpModule():
    """No test connects to a server; ProxyTests looks at the command itself."""
    proxy = patch("infrastructure.cloud.install_proxy")
    proxy.start()
    addModuleCleanup(proxy.stop)


class ProxyTests(TestCase):
    def test_the_web_proxy_is_set_up_like_the_one_on_the_main_server(self):
        script = cloud.proxy_script()
        compose = (Path(__file__).resolve().parents[2] / "docker-compose.prod.yml").read_text()
        self.assertIn(f"image: {cloud.PROXY_IMAGE}\n", compose)
        for flag in ("--providers.file.directory=/dynamic", "--entrypoints.websecure.address=:443", "acme.httpchallenge.entrypoint=web", "--serversTransport.forwardingTimeouts.dialTimeout=1s"):
            self.assertIn(flag, script)
            self.assertIn(flag, compose)


class FakeLinode:
    instances_created, deleted = [], []

    def __init__(self, token):
        self.token = token
        self.polls = 0

    def type_specs(self, type_id):
        return {"cpu": 2, "ram_mb": 4096, "disk_gb": 80, "monthly_cents": 2400}

    def create(self, **kw):
        FakeLinode.instances_created.append(kw)
        return {"id": 777}

    def get(self, instance_id):
        self.polls += 1
        return {"status": "running" if self.polls > 1 else "provisioning", "ipv4": ["203.0.113.7"]}

    def delete(self, instance_id):
        FakeLinode.deleted.append(instance_id)


class ProvisionTests(TestCase):
    def setUp(self):
        FakeLinode.instances_created, FakeLinode.deleted = [], []
        self.dir = tempfile.mkdtemp()
        self.key = Path(self.dir) / "deploy"
        self.key.write_text("PRIVATE")
        Path(str(self.key) + ".pub").write_text("ssh-ed25519 AAAATESTKEY runcify")
        self.account = CloudProviderAccount.objects.create(name="lin", provider="linode", credential_secret_ref="env:TEST_LINODE_TOKEN")
        self.req = ServerProvisionRequest.objects.create(account=self.account, name="eu-1", region="eu-central", plan_type="g6-standard-2")
        self.settings = override_settings(ALLOW_CLOUD_PROVISIONING=True, PROVISION_SSH_KEY_PATH=str(self.key))
        self.settings.enable()
        self.addCleanup(self.settings.disable)
        import os
        os.environ["TEST_LINODE_TOKEN"] = "tok"
        self.addCleanup(os.environ.pop, "TEST_LINODE_TOKEN", None)

    def _run(self, ready=lambda ip, key: True):
        return cloud.provision(self.req, sleep=lambda s: None, ready=ready, client_factory=FakeLinode)

    def test_success_registers_a_ready_docker_server(self):
        server = self._run()
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "ready")
        self.assertEqual((server.hostname_or_ip, server.command_runner, server.ssh_user, server.status), ("203.0.113.7", "ssh_docker", "runcify", "active"))
        self.assertEqual((server.total_ram_mb, int(server.total_cpu), server.monthly_cost_cents), (4096, 2, 2400))
        created = FakeLinode.instances_created[0]
        self.assertIn("AAAATESTKEY", created["public_key"])
        self.assertIn("get.docker.com", created["user_data"])
        self.assertNotIn("PRIVATE", str(created))  # the private key never leaves this machine

    def test_failure_deletes_the_machine_so_it_stops_billing(self):
        with self.assertRaises(cloud.ProvisioningError):
            self._run(ready=lambda ip, key: False)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "failed")
        self.assertEqual(FakeLinode.deleted, [777])
        self.assertIn("deleted", self.req.detail)
        self.assertFalse(Server.objects.filter(name="eu-1").exists())

    def test_off_by_default(self):
        with override_settings(ALLOW_CLOUD_PROVISIONING=False):
            with self.assertRaisesMessage(cloud.ProvisioningError, "switched off"):
                self._run()
        self.assertEqual(FakeLinode.instances_created, [])  # nothing was bought

    def test_a_key_is_made_when_none_is_given(self):
        with override_settings(PROVISION_SSH_KEY_PATH="", SERVER_KEYS_DIR=self.dir + "/keys"):
            path = cloud.deploy_key_path()
            self.assertEqual((Path(path).stat().st_mode & 0o777, cloud.deploy_key_path()), (0o600, path))
            self.assertTrue(cloud.public_key_for(path).startswith("ssh-ed25519 "))

    def test_token_comes_from_env_ref_or_encrypted_credential(self):
        self.assertEqual(cloud.token_for(self.account), "tok")
        other = CloudProviderAccount.objects.create(name="lin2", provider="linode")
        with self.assertRaises(cloud.ProvisioningError):
            cloud.token_for(other)
        IntegrationCredential.objects.create(service="linode", name="main", key="token", value="from-db")
        self.assertEqual(cloud.token_for(other), "from-db")

    def test_destroy_is_refused_while_customers_run_there_but_allowed_when_empty(self):
        server = self._run()
        self.req.refresh_from_db()
        from billing.tests import _ProjectFixtureTestCase  # noqa: F401  (loads fixtures' apps)
        from environments.models import Environment
        from projects.models import Project
        from workspaces.models import Workspace
        from django.contrib.auth import get_user_model

        owner = get_user_model().objects.create_user("o@x.test", "password12345")
        project = Project.objects.create(workspace=Workspace.objects.create(name="w", owner=owner), name="p", stack="node")
        env = Environment.objects.create(project=project, kind="production", branch="main", server=server, status="running")
        with self.assertRaisesMessage(cloud.ProvisioningError, "still run"):
            cloud.destroy(self.req, client_factory=FakeLinode)
        self.assertEqual(FakeLinode.deleted, [])
        Environment.objects.filter(pk=env.pk).update(status="stopped")
        cloud.destroy(self.req, client_factory=FakeLinode)
        server.refresh_from_db()
        self.assertEqual((server.status, FakeLinode.deleted), ("decommissioned", [777]))

    def test_task_skips_requests_that_are_not_queued(self):
        from infrastructure.tasks import provision_server

        self.req.set_status("ready")
        provision_server(str(self.req.pk))  # returns without touching the provider
        self.assertEqual(FakeLinode.instances_created, [])


class FakeHetznerHttp:
    """Stands in for requests.request so HetznerClient is tested without a network."""

    def __init__(self):
        self.calls, self.polls = [], 0

    def __call__(self, method, url, headers=None, timeout=None, **kw):
        from unittest.mock import Mock
        self.calls.append((method, url, kw))
        r = Mock(status_code=200, text="x")
        path = url.split("/v1", 1)[1]
        if path == "/server_types":
            r.json.return_value = {"server_types": [{"cores": 2, "memory": 4.0, "disk": 40, "prices": [{"price_monthly": {"gross": "4.51"}}]}]}
        elif path == "/ssh_keys" and method == "GET":
            r.json.return_value = {"ssh_keys": []}
        elif path == "/ssh_keys" and method == "POST":
            r.json.return_value = {"ssh_key": {"id": 5}}
        elif path == "/servers" and method == "POST":
            r.status_code = 201
            r.json.return_value = {"server": {"id": 99}}
        elif path == "/servers/99" and method == "GET":
            self.polls += 1
            r.json.return_value = {"server": {"status": "running" if self.polls > 1 else "initializing", "public_net": {"ipv4": {"ip": "198.51.100.9"}}}}
        elif method == "DELETE":
            r.text = ""
        return r


class HetznerTests(TestCase):
    def setUp(self):
        import os
        self.dir = tempfile.mkdtemp()
        self.key = Path(self.dir) / "deploy"
        self.key.write_text("PRIVATE")
        Path(str(self.key) + ".pub").write_text("ssh-ed25519 AAAATESTKEY runcify")
        self.account = CloudProviderAccount.objects.create(name="hz", provider="hetzner", credential_secret_ref="env:TEST_HZ_TOKEN")
        self.req = ServerProvisionRequest.objects.create(account=self.account, name="hz-1", region="fsn1", plan_type="cx22")
        os.environ["TEST_HZ_TOKEN"] = "tok"
        self.addCleanup(os.environ.pop, "TEST_HZ_TOKEN", None)
        self.settings = override_settings(ALLOW_CLOUD_PROVISIONING=True, PROVISION_SSH_KEY_PATH=str(self.key))
        self.settings.enable()
        self.addCleanup(self.settings.disable)

    def test_provisions_through_the_hetzner_api(self):
        from unittest.mock import patch
        http = FakeHetznerHttp()
        with patch("infrastructure.cloud.requests.request", http):
            server = cloud.provision(self.req, sleep=lambda s: None, ready=lambda ip, key: True)
        self.assertEqual((server.provider, server.hostname_or_ip, server.total_ram_mb, server.total_disk_gb, server.monthly_cost_cents), ("hetzner", "198.51.100.9", 4096, 40, 451))
        create = next(kw for m, u, kw in http.calls if m == "POST" and u.endswith("/servers"))["json"]
        self.assertEqual((create["server_type"], create["location"], create["image"], create["ssh_keys"]), ("cx22", "fsn1", "ubuntu-24.04", [5]))
        self.assertIn("get.docker.com", create["user_data"])
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "ready")

    def test_failure_deletes_the_machine(self):
        from unittest.mock import patch
        http = FakeHetznerHttp()
        with patch("infrastructure.cloud.requests.request", http):
            with self.assertRaises(cloud.ProvisioningError):
                cloud.provision(self.req, sleep=lambda s: None, ready=lambda ip, key: False)
        self.assertTrue(any(m == "DELETE" and u.endswith("/servers/99") for m, u, kw in http.calls))
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "failed")
        self.assertIn("deleted", self.req.detail)

    def test_unknown_server_type_is_explained(self):
        from unittest.mock import Mock, patch
        empty = Mock(status_code=200, text="x"); empty.json.return_value = {"server_types": []}
        with patch("infrastructure.cloud.requests.request", return_value=empty):
            with self.assertRaisesMessage(cloud.ProvisioningError, "cx22"):
                cloud.HetznerClient("t").type_specs("nope")

    def test_error_from_the_api_is_surfaced(self):
        from unittest.mock import Mock, patch
        bad = Mock(status_code=401, text="unauthorized")
        with patch("infrastructure.cloud.requests.request", return_value=bad):
            with self.assertRaisesMessage(cloud.ProvisioningError, "Hetzner API 401"):
                cloud.HetznerClient("t").get(1)

    def test_token_error_names_the_provider(self):
        import os
        os.environ.pop("TEST_HZ_TOKEN")
        with self.assertRaisesMessage(cloud.ProvisioningError, "Hetzner"):
            cloud.token_for(self.account)

    def test_unsupported_provider_is_refused_clearly(self):
        other = CloudProviderAccount.objects.create(name="gcp", provider="google_cloud")
        with self.assertRaisesMessage(cloud.ProvisioningError, "Linode, Hetzner, AWS"):
            cloud.client_class(other)


class FakeEc2:
    """Stands in for the boto3 EC2 client."""

    def __init__(self):
        self.calls, self.polls = [], 0

    def describe_instance_types(self, InstanceTypes):
        return {"InstanceTypes": [{"VCpuInfo": {"DefaultVCpus": 2}, "MemoryInfo": {"SizeInMiB": 4096}, "ProcessorInfo": {"SupportedArchitectures": ["arm64"]}}] if InstanceTypes != ["nope"] else []}

    def describe_key_pairs(self, **kw):
        return {"KeyPairs": []}

    def import_key_pair(self, **kw):
        self.calls.append(("import_key_pair", kw))

    def describe_security_groups(self, **kw):
        return {"SecurityGroups": []}

    def create_security_group(self, **kw):
        return {"GroupId": "sg-1"}

    def authorize_security_group_ingress(self, **kw):
        self.calls.append(("ingress", kw))

    def run_instances(self, **kw):
        self.calls.append(("run_instances", kw))
        return {"Instances": [{"InstanceId": "i-abc"}]}

    def describe_instances(self, InstanceIds):
        self.polls += 1
        return {"Reservations": [{"Instances": [{"State": {"Name": "running" if self.polls > 1 else "pending"}, "PublicIpAddress": "192.0.2.50"}]}]}

    def terminate_instances(self, **kw):
        self.calls.append(("terminate", kw))

    def create_image(self, **kw):
        self.calls.append(("create_image", kw))
        return {"ImageId": "ami-1"}

    def describe_images(self, ImageIds):
        return {"Images": [{"State": "available", "BlockDeviceMappings": [{"Ebs": {"SnapshotId": "snap-1"}}]}]}

    def deregister_image(self, **kw):
        self.calls.append(("deregister", kw))

    def delete_snapshot(self, **kw):
        self.calls.append(("delete_snapshot", kw))


class AwsTests(TestCase):
    def setUp(self):
        import os
        self.dir = tempfile.mkdtemp()
        self.key = Path(self.dir) / "deploy"
        self.key.write_text("PRIVATE")
        Path(str(self.key) + ".pub").write_text("ssh-ed25519 AAAATESTKEY runcify")
        self.account = CloudProviderAccount.objects.create(name="aws", provider="aws_ec2", credential_secret_ref="env:TEST_AWS")
        self.req = ServerProvisionRequest.objects.create(account=self.account, name="aws-1", region="eu-central-1", plan_type="t4g.medium")
        os.environ["TEST_AWS"] = "AKIATEST:secretvalue"
        self.addCleanup(os.environ.pop, "TEST_AWS", None)
        self.settings = override_settings(ALLOW_CLOUD_PROVISIONING=True, PROVISION_SSH_KEY_PATH=str(self.key))
        self.settings.enable()
        self.addCleanup(self.settings.disable)
        self.ec2 = FakeEc2()

        class Client(cloud.AwsClient):
            ec2 = self.ec2
            def _ami(self, arch):
                return f"ami-{arch}"
        self.Client = Client

    def test_provisions_an_ec2_instance(self):
        server = cloud.provision(self.req, sleep=lambda s: None, ready=lambda ip, key: True, client_factory=self.Client)
        self.assertEqual((server.provider, server.hostname_or_ip, server.total_ram_mb, int(server.total_cpu)), ("aws_ec2", "192.0.2.50", 4096, 2))
        run = next(kw for n, kw in self.ec2.calls if n == "run_instances")
        self.assertEqual((run["ImageId"], run["InstanceType"], run["SecurityGroupIds"]), ("ami-arm64", "t4g.medium", ["sg-1"]))
        self.assertEqual(run["MetadataOptions"], {"HttpTokens": "required"})
        self.assertIn("get.docker.com", run["UserData"])
        ports = [p["FromPort"] for p in next(kw for n, kw in self.ec2.calls if n == "ingress")["IpPermissions"]]
        self.assertEqual(ports, [22, 80, 443])
        self.req.refresh_from_db()
        self.assertEqual((self.req.status, self.req.instance_id), ("ready", "i-abc"))

    def test_failure_terminates_the_instance(self):
        with self.assertRaises(cloud.ProvisioningError):
            cloud.provision(self.req, sleep=lambda s: None, ready=lambda ip, key: False, client_factory=self.Client)
        self.assertIn(("terminate", {"InstanceIds": ["i-abc"]}), self.ec2.calls)

    def test_credential_and_region_are_checked(self):
        with self.assertRaisesMessage(cloud.ProvisioningError, "ACCESS_KEY_ID:SECRET"):
            cloud.AwsClient("justonepart", "eu-central-1")
        with self.assertRaisesMessage(cloud.ProvisioningError, "region"):
            cloud.AwsClient("a:b", "")

    def test_unknown_type_is_explained(self):
        with self.assertRaisesMessage(cloud.ProvisioningError, "t3.medium"):
            self.Client("a:b", "eu-central-1").type_specs("nope")

    def test_snapshot_and_delete(self):
        c = self.Client("a:b", "eu-central-1")
        ref = c.snapshot("i-abc", "weekly")
        self.assertEqual(ref, "ami-1")
        self.assertTrue(next(kw for n, kw in self.ec2.calls if n == "create_image")["NoReboot"])
        self.assertEqual(c.snapshot_status(ref), "ready")
        c.delete_snapshot(ref)
        self.assertIn(("delete_snapshot", {"SnapshotId": "snap-1"}), self.ec2.calls)


class SnapshotTests(TestCase):
    def setUp(self):
        import os
        from infrastructure.models import ServerSnapshot
        self.account = CloudProviderAccount.objects.create(name="hz", provider="hetzner", credential_secret_ref="env:TEST_HZ")
        os.environ["TEST_HZ"] = "tok"
        self.addCleanup(os.environ.pop, "TEST_HZ", None)
        self.server = Server.objects.create(name="s1", provider="hetzner", region="fsn1", hostname_or_ip="203.0.113.1", total_cpu=2, total_ram_mb=4096, total_disk_gb=40)
        self.req = ServerProvisionRequest.objects.create(account=self.account, name="s1", region="fsn1", plan_type="cx22", instance_id="99", server=self.server, status="ready")
        self.snap = ServerSnapshot.objects.create(server=self.server, label="s1-test")

    def _http(self, image_status="creating"):
        def call(method, url, headers=None, timeout=None, **kw):
            r = Mock(status_code=200, text="x")
            if url.endswith("/actions/create_image"):
                r.json.return_value = {"image": {"id": 4242}}
            elif "/images/" in url and method == "GET":
                r.json.return_value = {"image": {"status": image_status}}
            else:
                r.text = ""
            calls.append((method, url, kw))
            return r
        calls = []
        self.calls = calls
        return call

    def test_take_then_refresh_then_delete_on_hetzner(self):
        from unittest.mock import patch
        with patch("infrastructure.cloud.requests.request", self._http()):
            cloud.take_snapshot(self.snap)
        self.snap.refresh_from_db()
        self.assertEqual((self.snap.provider_ref, self.snap.status), ("4242", "creating"))
        with patch("infrastructure.cloud.requests.request", self._http("available")):
            self.assertEqual(cloud.refresh_snapshot(self.snap), "ready")
        with patch("infrastructure.cloud.requests.request", self._http()):
            cloud.delete_snapshot(self.snap)
        self.snap.refresh_from_db()
        self.assertEqual(self.snap.status, "deleted")
        self.assertTrue(any(m == "DELETE" and u.endswith("/images/4242") for m, u, kw in self.calls))

    def test_server_without_a_provision_request_is_refused(self):
        from infrastructure.models import ServerSnapshot
        other = Server.objects.create(name="manual", provider="other", region="x", hostname_or_ip="1.1.1.1", total_cpu=1, total_ram_mb=1024, total_disk_gb=10)
        with self.assertRaisesMessage(cloud.ProvisioningError, "cloud provisioning"):
            cloud.take_snapshot(ServerSnapshot.objects.create(server=other, label="x"))

    def test_task_marks_failure_instead_of_crashing(self):
        from infrastructure.models import ServerSnapshot
        from infrastructure.tasks import take_server_snapshot
        other = Server.objects.create(name="manual", provider="other", region="x", hostname_or_ip="1.1.1.1", total_cpu=1, total_ram_mb=1024, total_disk_gb=10)
        snap = ServerSnapshot.objects.create(server=other, label="x")
        take_server_snapshot(str(snap.pk))
        snap.refresh_from_db()
        self.assertEqual(snap.status, "failed")

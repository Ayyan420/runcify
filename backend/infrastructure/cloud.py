"""
Cloud server provisioning (Linode, Hetzner Cloud and AWS EC2) and whole-server snapshots. An operator asks for a server in the admin; a worker
creates the machine, installs Docker through cloud-init, waits until it can be reached over
SSH, and registers it as a Server the Docker engine can deploy to.

Guardrails, because this spends real money:
* off unless ALLOW_CLOUD_PROVISIONING=True, and only ever started by a person in the admin;
* a machine that fails to become usable is deleted again so it does not keep billing;
* a server that still hosts customer environments can never be destroyed from here.

NOTE: written against the public Linode v4, Hetzner Cloud v1 and AWS EC2 APIs and tested with mocks. It has not been
run against a live account.
"""

import base64
import logging
import os
import secrets
import shlex
import subprocess
import time
from decimal import Decimal
from pathlib import Path

import requests
from django.conf import settings

log = logging.getLogger(__name__)
API = "https://api.linode.com/v4"
SSH_USER = "runcify"
PROXY_IMAGE = "traefik:v3.6"  # the same as in docker-compose.prod.yml


class ProvisioningError(RuntimeError):
    pass


LABELS = {"linode": "Linode", "hetzner": "Hetzner", "contabo": "Contabo", "aws_ec2": "AWS"}


def token_for(account) -> str:
    """env:NAME in credential_secret_ref, else an active IntegrationCredential for the account's provider with key 'token'."""
    ref = (account.credential_secret_ref or "").strip()
    if ref.startswith("env:"):
        value = os.environ.get(ref[4:], "")
        if value:
            return value
    from infrastructure.models import IntegrationCredential

    row = IntegrationCredential.objects.filter(service=account.provider, key="token", is_active=True).first()
    if row and row.value:
        return row.value
    label = LABELS.get(account.provider, account.provider)
    raise ProvisioningError(f"No {label} API token found. Set credential_secret_ref to env:YOUR_VAR, or add a {label} credential with key 'token'.")


class LinodeClient:
    def __init__(self, token: str):
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def _call(self, method: str, path: str, **kw):
        res = requests.request(method, f"{API}{path}", headers=self.headers, timeout=30, **kw)
        if res.status_code >= 400:
            raise ProvisioningError(f"Linode API {res.status_code}: {res.text[:300]}")
        return res.json() if res.text else {}

    def type_specs(self, type_id: str) -> dict:
        t = self._call("GET", f"/linode/types/{type_id}")
        return {"cpu": t["vcpus"], "ram_mb": t["memory"], "disk_gb": t["disk"] // 1024, "monthly_cents": int(round(t["price"]["monthly"] * 100))}

    def create(self, *, label: str, region: str, type_id: str, root_pass: str, public_key: str, user_data: str) -> dict:
        return self._call("POST", "/linode/instances", json={
            "label": label, "region": region, "type": type_id, "image": "linode/ubuntu24.04", "root_pass": root_pass,
            "authorized_keys": [public_key], "booted": True, "backups_enabled": False, "tags": ["runcify"],
            "metadata": {"user_data": base64.b64encode(user_data.encode()).decode()},
        })

    def get(self, instance_id: int) -> dict:
        return self._call("GET", f"/linode/instances/{instance_id}")

    def delete(self, instance_id: int) -> None:
        self._call("DELETE", f"/linode/instances/{instance_id}")

    def power(self, instance_id, on: bool) -> None:
        self._call("POST", f"/linode/instances/{instance_id}/{'boot' if on else 'shutdown'}")

    # Whole-server snapshots: a Linode "image" made from the main disk (works without the paid Backups add-on).
    def snapshot(self, instance_id, label: str) -> str:
        disks = self._call("GET", f"/linode/instances/{instance_id}/disks").get("data") or []
        disk = next((d for d in disks if d.get("filesystem") != "swap"), None)
        if not disk:
            raise ProvisioningError("This Linode has no disk to snapshot.")
        return str(self._call("POST", "/images", json={"disk_id": disk["id"], "label": label[:50], "description": "Runcify snapshot"})["id"])

    def snapshot_status(self, ref: str) -> str:
        state = self._call("GET", f"/images/{ref}").get("status", "")
        return {"available": "ready", "creating": "creating", "pending_upload": "creating"}.get(state, "failed" if state else "creating")

    def delete_snapshot(self, ref: str) -> None:
        self._call("DELETE", f"/images/{ref}")


class HetznerClient:
    """Hetzner Cloud. Presents the same small interface as LinodeClient (type_specs, create, get, delete)."""

    API = "https://api.hetzner.cloud/v1"

    def __init__(self, token: str):
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def _call(self, method: str, path: str, **kw):
        res = requests.request(method, f"{self.API}{path}", headers=self.headers, timeout=30, **kw)
        if res.status_code >= 400:
            raise ProvisioningError(f"Hetzner API {res.status_code}: {res.text[:300]}")
        return res.json() if res.text else {}

    def type_specs(self, type_id: str) -> dict:
        rows = self._call("GET", "/server_types", params={"name": type_id}).get("server_types") or []
        if not rows:
            raise ProvisioningError(f"Hetzner has no server type called {type_id}. Examples: cx22, cpx21, cax11.")
        t = rows[0]
        prices = t.get("prices") or []
        monthly = Decimal(str(prices[0]["price_monthly"]["gross"])) if prices else Decimal(0)
        return {"cpu": t["cores"], "ram_mb": int(Decimal(str(t["memory"])) * 1024), "disk_gb": t["disk"], "monthly_cents": int(monthly * 100)}

    def _ssh_key_id(self, public_key: str) -> int:
        import hashlib

        name = "runcify-" + hashlib.sha256(public_key.encode()).hexdigest()[:10]
        found = self._call("GET", "/ssh_keys", params={"name": name}).get("ssh_keys") or []
        if found:
            return found[0]["id"]
        return self._call("POST", "/ssh_keys", json={"name": name, "public_key": public_key})["ssh_key"]["id"]

    def create(self, *, label: str, region: str, type_id: str, root_pass: str, public_key: str, user_data: str) -> dict:
        # root_pass is unused: with an SSH key registered Hetzner sets no root password and sends no email.
        body = {"name": label, "server_type": type_id, "image": "ubuntu-24.04", "location": region, "ssh_keys": [self._ssh_key_id(public_key)],
                "user_data": user_data, "start_after_create": True, "labels": {"managed-by": "runcify"}}
        return {"id": self._call("POST", "/servers", json=body)["server"]["id"]}

    def get(self, instance_id: int) -> dict:
        server = self._call("GET", f"/servers/{instance_id}")["server"]
        ip = ((server.get("public_net") or {}).get("ipv4") or {}).get("ip", "")
        return {"status": "running" if server.get("status") == "running" else server.get("status", ""), "ipv4": [ip] if ip else []}

    def delete(self, instance_id: int) -> None:
        self._call("DELETE", f"/servers/{instance_id}")

    def power(self, instance_id, on: bool) -> None:
        self._call("POST", f"/servers/{instance_id}/actions/{'poweron' if on else 'shutdown'}")

    def snapshot(self, instance_id, label: str) -> str:
        body = {"type": "snapshot", "description": label[:60], "labels": {"managed-by": "runcify"}}
        return str(self._call("POST", f"/servers/{instance_id}/actions/create_image", json=body)["image"]["id"])

    def snapshot_status(self, ref: str) -> str:
        state = self._call("GET", f"/images/{ref}")["image"].get("status", "")
        return {"available": "ready", "creating": "creating"}.get(state, "failed")

    def delete_snapshot(self, ref: str) -> None:
        self._call("DELETE", f"/images/{ref}")


class AwsClient:
    """
    AWS EC2 through boto3. The credential is "ACCESS_KEY_ID:SECRET_ACCESS_KEY" (an IAM user that may run, describe, terminate
    and image instances, import key pairs and manage one security group). The region is the account region, e.g. eu-central-1.
    A machine type is an EC2 instance type such as t3.medium or t4g.medium (Arm). The price is not looked up (AWS has no simple
    price call): the monthly cost on the new Server is 0 until you fill it in.
    """

    needs_region = True
    GROUP = "runcify-servers"
    DISK_GB = 40

    def __init__(self, token: str, region: str = ""):
        key, _, secret = token.partition(":")
        if not (key and secret):
            raise ProvisioningError("The AWS credential must look like ACCESS_KEY_ID:SECRET_ACCESS_KEY.")
        if not region:
            raise ProvisioningError("Set the AWS region, for example eu-central-1.")
        self.region, self._key, self._secret = region, key, secret
        self._ec2_client = None

    @property
    def ec2(self):
        if self._ec2_client is None:
            import boto3

            self._ec2_client = boto3.client("ec2", region_name=self.region, aws_access_key_id=self._key, aws_secret_access_key=self._secret)
        return self._ec2_client

    def _guard(self, fn, *a, **kw):
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return fn(*a, **kw)
        except (ClientError, BotoCoreError) as exc:
            raise ProvisioningError(f"AWS: {str(exc)[:300]}") from exc

    def _arch(self, type_id: str) -> str:
        info = self._guard(self.ec2.describe_instance_types, InstanceTypes=[type_id])["InstanceTypes"]
        if not info:
            raise ProvisioningError(f"AWS has no instance type called {type_id} here.")
        return "arm64" if "arm64" in info[0]["ProcessorInfo"]["SupportedArchitectures"] else "amd64"

    def type_specs(self, type_id: str) -> dict:
        info = self._guard(self.ec2.describe_instance_types, InstanceTypes=[type_id])["InstanceTypes"]
        if not info:
            raise ProvisioningError(f"AWS has no instance type called {type_id} here. Examples: t3.medium, t4g.medium.")
        t = info[0]
        return {"cpu": t["VCpuInfo"]["DefaultVCpus"], "ram_mb": t["MemoryInfo"]["SizeInMiB"], "disk_gb": self.DISK_GB, "monthly_cents": 0}

    def _key_pair(self, public_key: str) -> str:
        import hashlib

        name = "runcify-" + hashlib.sha256(public_key.encode()).hexdigest()[:10]
        existing = self._guard(self.ec2.describe_key_pairs, Filters=[{"Name": "key-name", "Values": [name]}])["KeyPairs"]
        if not existing:
            self._guard(self.ec2.import_key_pair, KeyName=name, PublicKeyMaterial=public_key.encode())
        return name

    def _security_group(self) -> str:
        found = self._guard(self.ec2.describe_security_groups, Filters=[{"Name": "group-name", "Values": [self.GROUP]}])["SecurityGroups"]
        if found:
            return found[0]["GroupId"]
        gid = self._guard(self.ec2.create_security_group, GroupName=self.GROUP, Description="Runcify servers: SSH, HTTP, HTTPS")["GroupId"]
        perms = [{"IpProtocol": "tcp", "FromPort": p, "ToPort": p, "IpRanges": [{"CidrIp": "0.0.0.0/0"}], "Ipv6Ranges": [{"CidrIpv6": "::/0"}]} for p in (22, 80, 443)]
        self._guard(self.ec2.authorize_security_group_ingress, GroupId=gid, IpPermissions=perms)
        return gid

    def _ami(self, arch: str) -> str:
        import boto3

        ssm = boto3.client("ssm", region_name=self.region, aws_access_key_id=self._key, aws_secret_access_key=self._secret)
        name = f"/aws/service/canonical/ubuntu/server/24.04/stable/current/{arch}/hvm/ebs-gp3/ami-id"
        return self._guard(ssm.get_parameter, Name=name)["Parameter"]["Value"]

    def create(self, *, label: str, region: str, type_id: str, root_pass: str, public_key: str, user_data: str) -> dict:
        # root_pass is unused: SSH key only. region is the client's own region.
        run = self._guard(
            self.ec2.run_instances, ImageId=self._ami(self._arch(type_id)), InstanceType=type_id, MinCount=1, MaxCount=1,
            KeyName=self._key_pair(public_key), SecurityGroupIds=[self._security_group()], UserData=user_data,
            BlockDeviceMappings=[{"DeviceName": "/dev/sda1", "Ebs": {"VolumeSize": self.DISK_GB, "VolumeType": "gp3", "DeleteOnTermination": True}}],
            MetadataOptions={"HttpTokens": "required"},
            TagSpecifications=[{"ResourceType": "instance", "Tags": [{"Key": "Name", "Value": label}, {"Key": "managed-by", "Value": "runcify"}]}],
        )
        return {"id": run["Instances"][0]["InstanceId"]}

    def get(self, instance_id) -> dict:
        res = self._guard(self.ec2.describe_instances, InstanceIds=[str(instance_id)])["Reservations"]
        inst = res[0]["Instances"][0] if res else {}
        ip = inst.get("PublicIpAddress", "")
        return {"status": inst.get("State", {}).get("Name", ""), "ipv4": [ip] if ip else []}

    def delete(self, instance_id) -> None:
        self._guard(self.ec2.terminate_instances, InstanceIds=[str(instance_id)])

    def power(self, instance_id, on: bool) -> None:
        self._guard(self.ec2.start_instances if on else self.ec2.stop_instances, InstanceIds=[str(instance_id)])

    def snapshot(self, instance_id, label: str) -> str:
        # NoReboot keeps customer sites up; the image is crash-consistent (like pulling the plug), which Postgres and Docker survive.
        return self._guard(self.ec2.create_image, InstanceId=str(instance_id), Name=f"{label[:60]}-{secrets.token_hex(3)}", NoReboot=True,
                           TagSpecifications=[{"ResourceType": "image", "Tags": [{"Key": "managed-by", "Value": "runcify"}]}])["ImageId"]

    def snapshot_status(self, ref: str) -> str:
        images = self._guard(self.ec2.describe_images, ImageIds=[ref])["Images"]
        state = images[0]["State"] if images else "failed"
        return {"available": "ready", "pending": "creating"}.get(state, "failed")

    def delete_snapshot(self, ref: str) -> None:
        images = self._guard(self.ec2.describe_images, ImageIds=[ref])["Images"]
        self._guard(self.ec2.deregister_image, ImageId=ref)
        for img in images:
            for m in img.get("BlockDeviceMappings", []):
                if m.get("Ebs", {}).get("SnapshotId"):
                    self._guard(self.ec2.delete_snapshot, SnapshotId=m["Ebs"]["SnapshotId"])


class ContaboClient:
    """
    Contabo. The credential is "CLIENT_ID:CLIENT_SECRET:API_USER:API_PASSWORD" (Customer control panel, API; the password may contain colons).
    A machine type is a product id such as V45; a region is EU, US-central, SIN ... Contabo bills by the month: deleting cancels at the end of the paid month.
    There is no call that tells size or price of a product, so they are read from the machine once it exists, and the cost stays 0 until you fill it in.
    """

    AUTH = "https://auth.contabo.com/auth/realms/contabo/protocol/openid-connect/token"
    API = "https://api.contabo.com/v1"

    def __init__(self, token: str):
        parts = token.split(":", 3)
        if len(parts) != 4:
            raise ProvisioningError("The Contabo credential must be CLIENT_ID:CLIENT_SECRET:API_USER:API_PASSWORD.")
        self.credential = parts

    def _call(self, method: str, path: str, **kw):
        import uuid

        client_id, secret, user, password = self.credential
        res = requests.post(self.AUTH, timeout=30, data={"client_id": client_id, "client_secret": secret, "username": user, "password": password, "grant_type": "password"})
        if res.status_code >= 400:
            raise ProvisioningError(f"Contabo refused the sign-in ({res.status_code}). Check the four parts of the credential.")
        headers = {"Authorization": f"Bearer {res.json()['access_token']}", "x-request-id": str(uuid.uuid4()), "x-trace-id": "runcify"}
        res = requests.request(method, f"{self.API}{path}", headers=headers, timeout=60, **kw)
        if res.status_code >= 400:
            raise ProvisioningError(f"Contabo API {res.status_code}: {res.text[:300]}")
        return res.json() if res.text else {}

    def _machine(self, instance_id) -> dict:
        return (self._call("GET", f"/compute/instances/{instance_id}").get("data") or [{}])[0]

    def type_specs(self, type_id: str) -> dict:
        return {"cpu": 0, "ram_mb": 0, "disk_gb": 0, "monthly_cents": 0}  # not known before the machine exists: see machine_specs

    def machine_specs(self, instance_id) -> dict:
        m = self._machine(instance_id)
        return {"cpu": m.get("cpuCores") or 0, "ram_mb": int(m.get("ramMb") or 0), "disk_gb": int(m.get("diskMb") or 0) // 1024, "monthly_cents": 0}

    def create(self, *, label: str, region: str, type_id: str, root_pass: str, public_key: str, user_data: str) -> dict:
        images = self._call("GET", "/compute/images", params={"standardImage": "true", "size": 100}).get("data") or []
        image = next((i["imageId"] for want in ("24.04", "22.04") for i in images if "ubuntu" in i.get("name", "").lower() and want in i["name"]), None)
        if not image:
            raise ProvisioningError("Contabo offers no Ubuntu 24.04 or 22.04 image to this account.")
        body = {"imageId": image, "productId": type_id, "region": region, "period": 1, "displayName": label, "userData": user_data}
        return {"id": self._call("POST", "/compute/instances", json=body)["data"][0]["instanceId"]}

    def get(self, instance_id) -> dict:
        m = self._machine(instance_id)
        ip = ((m.get("ipConfig") or {}).get("v4") or {}).get("ip", "")
        return {"status": m.get("status", ""), "ipv4": [ip] if ip else []}

    def delete(self, instance_id) -> None:
        self._call("POST", f"/compute/instances/{instance_id}/cancel", json={})

    def power(self, instance_id, on: bool) -> None:
        self._call("POST", f"/compute/instances/{instance_id}/actions/{'start' if on else 'shutdown'}", json={})

    # A Contabo snapshot belongs to its machine, so the reference carries both ids.
    def snapshot(self, instance_id, label: str) -> str:
        made = self._call("POST", f"/compute/instances/{instance_id}/snapshots", json={"name": label[:30], "description": "Runcify snapshot"})
        return f"{instance_id}/{made['data'][0]['snapshotId']}"

    def snapshot_status(self, ref: str) -> str:
        machine, _, snap = ref.partition("/")
        return "ready" if self._call("GET", f"/compute/instances/{machine}/snapshots/{snap}").get("data") else "creating"

    def delete_snapshot(self, ref: str) -> None:
        machine, _, snap = ref.partition("/")
        self._call("DELETE", f"/compute/instances/{machine}/snapshots/{snap}")


CLIENTS = {"linode": LinodeClient, "hetzner": HetznerClient, "contabo": ContaboClient, "aws_ec2": AwsClient}


def make_client(cls, token: str, region: str = ""):
    return cls(token, region) if getattr(cls, "needs_region", False) else cls(token)


def client_class(account):
    try:
        return CLIENTS[account.provider]
    except KeyError:
        raise ProvisioningError(f"Provisioning is not available for {account.get_provider_display()} yet. Supported: Linode, Hetzner, AWS EC2.") from None


def cloud_init(public_key: str) -> str:
    """Installs Docker and creates the unprivileged `runcify` deploy user with the platform's key."""
    return f"""#cloud-config
package_update: true
users:
  - name: {SSH_USER}
    groups: [docker]
    shell: /bin/bash
    lock_passwd: true
    ssh_authorized_keys:
      - {public_key}
runcmd:
  - curl -fsSL https://get.docker.com | sh
  - usermod -aG docker {SSH_USER}
  - ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
"""


def public_key_for(private_key_path: str) -> str:
    pub = Path(private_key_path + ".pub")
    if not pub.is_file():
        raise ProvisioningError(f"The public key {pub} was not found next to the private key.")
    return pub.read_text().strip()


def deploy_key_path() -> str:
    """The private key for new servers: PROVISION_SSH_KEY_PATH, or one made here the first time it is needed."""
    if settings.PROVISION_SSH_KEY_PATH:
        return settings.PROVISION_SSH_KEY_PATH
    path = Path(settings.SERVER_KEYS_DIR) / "runcify_deploy"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        done = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "runcify", "-f", str(path)], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        if done.returncode and not path.is_file():
            raise ProvisioningError(f"Could not make an SSH key in {path.parent}: {done.stderr.decode(errors='replace')[:200]}")
    return str(path)


def proxy_script() -> str:
    """Starts the web server (Traefik) that receives the visitors of a server, set up like the one in docker-compose.prod.yml."""
    from decouple import config

    network, resolver = config("DOCKER_PROXY_NETWORK", default="runcify-proxy"), config("TRAEFIK_CERT_RESOLVER", default="letsencrypt")
    volume, email = config("TRAEFIK_DYNAMIC_VOLUME", default="runcify-traefik-dynamic"), config("ACME_EMAIL", default="")
    flags = [
        "--providers.docker=true", "--providers.docker.exposedByDefault=false", f"--providers.docker.network={network}",
        "--providers.file.directory=/dynamic", "--providers.file.watch=true",
        "--entrypoints.web.address=:80", "--entrypoints.web.http.redirections.entrypoint.to=websecure", "--entrypoints.websecure.address=:443",
        "--entrypoints.websecure.transport.respondingTimeouts.readTimeout=0", "--serversTransport.forwardingTimeouts.dialTimeout=1s",
        f"--certificatesresolvers.{resolver}.acme.email={email}", f"--certificatesresolvers.{resolver}.acme.storage=/letsencrypt/acme.json",
        f"--certificatesresolvers.{resolver}.acme.httpchallenge.entrypoint=web",
    ]
    run = ["docker", "run", "-d", "--name", "runcify-traefik", "--restart", "always", "--network", network, "-p", "80:80", "-p", "443:443",
           "-v", "/var/run/docker.sock:/var/run/docker.sock:ro", "-v", "runcify_letsencrypt:/letsencrypt", "-v", f"{volume}:/dynamic:ro", PROXY_IMAGE, *flags]
    q = shlex.quote
    return (f"set -e; docker network inspect {q(network)} >/dev/null 2>&1 || docker network create {q(network)} >/dev/null; "
            f"docker rm -f runcify-traefik >/dev/null 2>&1 || true; {shlex.join(run)} >/dev/null")


def install_proxy(ip: str, key_path: str, user: str = SSH_USER, port: int = 22) -> None:
    """Without it nobody can open an app on that server. Safe to run again: certificates are kept in a volume."""
    cmd = ["ssh", "-p", str(port), *(["-i", key_path, "-o", "IdentitiesOnly=yes"] if key_path else []), "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=15", "-o", "BatchMode=yes", f"{user}@{ip}", proxy_script()]
    done = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
    if done.returncode:
        raise ProvisioningError(f"The web proxy could not be started on {ip}: {done.stderr.decode(errors='replace').strip()[-300:]}")


def docker_ready(ip: str, key_path: str) -> bool:
    """True when `docker info` works over SSH as the deploy user."""
    cmd = ["ssh", "-i", key_path, "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes",
           f"{SSH_USER}@{ip}", "docker info >/dev/null 2>&1 && echo ready"]
    done = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=40)
    return done.returncode == 0 and b"ready" in done.stdout


def provision(req, *, sleep=time.sleep, ready=docker_ready, client_factory=None):
    """
    Runs one ServerProvisionRequest to completion. On any failure after the machine
    exists it is deleted again, and the reason is stored on the request.
    """
    from infrastructure.models import Server

    if not settings.ALLOW_CLOUD_PROVISIONING:
        raise ProvisioningError("Cloud provisioning is switched off. Set ALLOW_CLOUD_PROVISIONING=True to allow it.")
    key_path = deploy_key_path()
    client = make_client(client_factory or client_class(req.account), token_for(req.account), req.region)
    specs = client.type_specs(req.plan_type)
    if req.project_id and specs["ram_mb"]:  # checked before anything is bought
        from infrastructure.dedicated import needed_ram_mb

        need = needed_ram_mb(req.project.subscription.plan)
        if specs["ram_mb"] < need:
            raise ProvisioningError(f"{req.plan_type} has {specs['ram_mb']} MB of memory and the plan needs about {need} MB. Nothing was bought. Choose a bigger size on the plan.")
    instance = None
    try:
        req.set_status("creating", "Creating the machine")
        instance = client.create(
            label=req.name, region=req.region, type_id=req.plan_type, root_pass=secrets.token_urlsafe(32),
            public_key=public_key_for(key_path), user_data=cloud_init(public_key_for(key_path)),
        )
        req.instance_id = str(instance["id"])
        req.save(update_fields=["instance_id"])

        req.set_status("booting", "Waiting for the machine to start")
        ip = ""
        for _ in range(60):
            data = client.get(instance["id"])
            if data.get("status") == "running" and data.get("ipv4"):
                ip = data["ipv4"][0]
                break
            sleep(10)
        if not ip:
            raise ProvisioningError("The machine did not start within 10 minutes.")

        req.set_status("installing", f"Installing Docker on {ip}")
        for _ in range(60):
            if ready(ip, key_path):
                break
            sleep(10)
        else:
            raise ProvisioningError("Docker was not ready within 10 minutes.")

        req.set_status("installing", "Starting the web proxy")
        install_proxy(ip, key_path)
        if hasattr(client, "machine_specs"):
            specs = client.machine_specs(instance["id"])
        server = Server.objects.create(
            name=req.name, provider=req.account.provider, region=req.region_code or req.region, hostname_or_ip=ip,
            total_cpu=Decimal(specs["cpu"]), total_ram_mb=specs["ram_mb"], total_disk_gb=specs["disk_gb"],
            monthly_cost_cents=specs["monthly_cents"], command_runner="ssh_docker", ssh_user=SSH_USER, ssh_port=22, ssh_key_path=key_path,
            deployment_engine_ref=req.instance_id, status="active",
            is_dedicated=bool(req.project_id), dedicated_to_workspace=req.project.workspace if req.project_id else None,
        )
        req.server = server
        req.save(update_fields=["server"])
        req.set_status("ready", f"Ready at {ip}")
        return server
    except Exception as exc:
        log.exception("provisioning %s failed", req.name)
        cleanup = ""
        if instance:
            try:
                client.delete(instance["id"])
                cleanup = " The machine was deleted so it does not keep billing."
            except Exception as dexc:  # tell the operator plainly, this one costs money
                cleanup = f" WARNING: could not delete machine {instance['id']} ({dexc}). Delete it at {LABELS.get(req.account.provider, 'your cloud provider')} to stop billing."
        req.set_status("failed", f"{exc}.{cleanup}"[:900])
        raise


def destroy(req, *, client_factory=None) -> None:
    """Deletes the cloud machine. Refused while any live customer environment is still placed on it."""
    server = req.server
    if server and server.environments.exclude(status__in=["stopped", "deleting"]).exists():
        raise ProvisioningError("Customer environments still run on this server. Move or delete them first.")
    if req.instance_id:
        make_client(client_factory or client_class(req.account), token_for(req.account), req.region).delete(int(req.instance_id) if req.instance_id.isdigit() else req.instance_id)
    if server:
        server.status = "decommissioned"
        server.save(update_fields=["status"])
    req.set_status("destroyed", "The machine was deleted.")


def power(server, on: bool, *, force: bool = False, client_factory=None) -> None:
    """Switches a cloud machine on or off at the provider. Off is refused while customer apps run there, unless forced.
    A machine that is off gets no new projects. Providers go on charging for one that is only switched off."""
    req = getattr(server, "provision_request", None)
    if not req or not req.instance_id:
        raise ProvisioningError("Only servers created through cloud provisioning can be switched on and off from here.")
    running = server.environments.filter(status="running").count()
    if not on and running and not force:
        raise ProvisioningError(f"{running} customer environment(s) run on this server and would go offline. Move them first, or confirm that you want this.")
    make_client(client_factory or client_class(req.account), token_for(req.account), req.region).power(req.instance_id, on)
    server.status = "active" if on else "maintenance"
    server.save(update_fields=["status"])


def refresh_address(server, *, client_factory=None) -> bool:
    """An AWS machine gets a new public address every time it is switched on. Returns True when the address changed."""
    req = server.provision_request
    found = make_client(client_factory or client_class(req.account), token_for(req.account), req.region).get(req.instance_id).get("ipv4") or []
    if found and found[0] != server.hostname_or_ip:
        server.hostname_or_ip = found[0]
        server.save(update_fields=["hostname_or_ip"])
        return True
    return False


def take_snapshot(snap, *, client_factory=None) -> None:
    """Starts a provider snapshot of the cloud machine behind snap.server. snap is an infrastructure.ServerSnapshot."""
    req = getattr(snap.server, "provision_request", None)
    if not req or not req.instance_id:
        raise ProvisioningError("Only servers created through Runcify's cloud provisioning can be snapshotted from here.")
    client = make_client(client_factory or client_class(req.account), token_for(req.account), req.region)
    snap.provider_ref = client.snapshot(req.instance_id, snap.label)
    snap.status = "creating"
    snap.detail = "The provider is copying the disk. This takes a few minutes up to an hour."
    snap.save(update_fields=["provider_ref", "status", "detail"])


def refresh_snapshot(snap, *, client_factory=None) -> str:
    req = snap.server.provision_request
    client = make_client(client_factory or client_class(req.account), token_for(req.account), req.region)
    state = client.snapshot_status(snap.provider_ref)
    if state != snap.status:
        snap.status = state
        snap.detail = "Ready. Restore it from your cloud provider's console (see docs/dev/22-cloud-provisioning.md)." if state == "ready" else "The provider reported a failure."
        snap.save(update_fields=["status", "detail"])
    return state


def delete_snapshot(snap, *, client_factory=None) -> None:
    req = snap.server.provision_request
    if snap.provider_ref:
        make_client(client_factory or client_class(req.account), token_for(req.account), req.region).delete_snapshot(snap.provider_ref)
    snap.status, snap.detail = "deleted", "Deleted at the provider."
    snap.save(update_fields=["status", "detail"])

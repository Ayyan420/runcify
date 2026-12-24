from django.db import models
from encrypted_model_fields.fields import EncryptedCharField, EncryptedTextField

from core.models import TimestampedModel


class Server(TimestampedModel):
    """
    docs/dev/13-infrastructure-and-placement.md: a physical/cloud host you
    (the operator) have provisioned -- Linode, EC2, Hetzner, etc. Customer
    Environments get scheduled onto one of these; customers never see this
    model directly, only the Ops Panel does.
    """

    PROVIDER_CHOICES = [
        ("linode", "Linode"),
        ("aws_ec2", "AWS EC2"),
        ("hetzner", "Hetzner"),
        ("contabo", "Contabo"),
        ("other", "Other"),
    ]
    STATUS_CHOICES = [
        ("active", "Active"),
        ("maintenance", "Maintenance"),
        ("decommissioned", "Decommissioned"),
    ]
    COMMAND_RUNNER_CHOICES = [
        ("disabled", "Disabled"),
        ("ssh_docker", "SSH + Docker CLI"),
        ("coolify_api", "Coolify API"),
        # Coolify 4.3.18 has no application command-execution REST endpoint
        # at all (confirmed against a real instance: every plausible path
        # 404s) -- "Coolify API" above assumes one exists and doesn't work
        # on this version. When Coolify and the Runcify worker run on the
        # same Docker host (true for a local/small install like ours),
        # this execs directly via the local Docker CLI instead, the same
        # way deployment_engine/coolify_engine.py's shell_target() already
        # does for the dashboard's Shell tab.
        ("local_docker", "Local Docker CLI (same host as Coolify)"),
    ]

    name = models.CharField(max_length=100, unique=True)
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES)
    region = models.CharField(max_length=100)
    hostname_or_ip = models.CharField(max_length=255)

    total_cpu = models.DecimalField(max_digits=5, decimal_places=1)
    total_ram_mb = models.PositiveIntegerField()
    total_disk_gb = models.PositiveIntegerField()

    # docs/dev/13-infrastructure-and-placement.md placement policy: a
    # dedicated server is pinned to exactly one workspace (Enterprise
    # tier); a shared server hosts environments from many workspaces,
    # each resource-limited via Docker --cpus/--memory.
    is_dedicated = models.BooleanField(default=False)
    dedicated_to_workspace = models.ForeignKey(
        "workspaces.Workspace",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dedicated_servers",
    )

    tags = models.JSONField(default=list, blank=True)  # e.g. ["region:eu", "tier:pro"]
    monthly_cost_cents = models.PositiveIntegerField(
        default=0, help_text="What this server costs you -- for margin visibility, not customer-facing."
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    is_draining = models.BooleanField(default=False, help_text="Stop placing NEW environments here. Running ones are untouched. For maintenance or retirement.")

    # docs/install/04-deployment-engine-setup.md: the id Coolify (or
    # whichever engine) uses to identify this server when scheduling a
    # deploy onto it -- see deployment_engine/coolify_engine.py.
    deployment_engine_ref = models.CharField(max_length=255, blank=True)
    command_runner = models.CharField(
        max_length=20,
        choices=COMMAND_RUNNER_CHOICES,
        default="disabled",
        help_text="How Runcify may run internal maintenance commands such as Odoo module updates.",
    )
    ssh_user = models.CharField(max_length=100, blank=True)
    ssh_port = models.PositiveIntegerField(default=22)
    ssh_key_path = models.CharField(
        max_length=500,
        blank=True,
        help_text="Path on the backend worker host to the private key for SSH + Docker command execution.",
    )
    # infrastructure/tasks.py's check_storage_capacity: set the first time
    # this server is found below PlatformConfig.min_free_disk_percent, so
    # the operator gets one real email, not a fresh one every hour it
    # stays low. Cleared once the server is back above the threshold, so
    # a later drop alerts again.
    last_capacity_alert_at = models.DateTimeField(null=True, blank=True)
    last_load_alert_at = models.DateTimeField(null=True, blank=True, editable=False)  # infrastructure/tasks.py's check_server_load, same idea

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.get_provider_display()}, {self.region})"

    def allocated_ram_mb(self) -> int:
        """Sum of RAM already committed to running/provisioning Environments on this server."""
        from environments.models import Environment

        envs = Environment.objects.filter(server=self).exclude(status__in=["stopped", "deleting"])
        total = 0
        for env in envs:
            plan = getattr(getattr(env.project, "subscription", None), "plan", None)
            if not plan:
                continue
            total += env.ram_mb_override or (plan.production_ram_mb if env.kind == "production" else plan.staging_ram_mb)
        return total

    def free_ram_mb(self) -> int:
        return self.total_ram_mb - self.allocated_ram_mb()

    def allocated_storage_gb(self) -> int:
        """
        Sum of storage already committed to running/provisioning
        Environments on this server -- same shape as allocated_ram_mb().
        Plan.storage_gb has no separate production/staging split (unlike
        RAM), so every environment counts the same plan.storage_gb;
        Subscription.extra_storage_gb (a real, billed add-on) only
        applies once per project, on top of its production environment,
        matching how extra_ram_gb is also production-only.
        """
        from environments.models import Environment

        envs = Environment.objects.filter(server=self).exclude(status__in=["stopped", "deleting"])
        total = 0
        for env in envs:
            subscription = getattr(env.project, "subscription", None)
            plan = getattr(subscription, "plan", None)
            if not plan:
                continue
            total += plan.storage_gb
            if env.kind == "production":
                total += getattr(subscription, "extra_storage_gb", 0)
        return total

    def free_disk_gb(self) -> int:
        return self.total_disk_gb - self.allocated_storage_gb()

    def available_disk_gb(self, reserve_percent: int = 0) -> float:
        """
        free_disk_gb() minus a reserved slice of the server's total disk --
        the real number capacity checks should compare a requested
        increase against, so a shared server is never let all the way to
        100% full. reserve_percent normally comes from
        PlatformConfig.min_free_disk_percent (see min_free_disk_percent()
        below), not hardcoded, so an operator can tune it without a
        deploy.
        """
        reserved_gb = self.total_disk_gb * reserve_percent / 100
        return self.free_disk_gb() - reserved_gb


class ServerSample(TimestampedModel):
    """How busy a whole server is (not only customer apps), read every five minutes by infrastructure/tasks.py."""

    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="samples")
    cpu_percent = models.FloatField()
    ram_percent = models.FloatField()
    disk_percent = models.FloatField()

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["server", "-created_at"])]


class BackupStorage(TimestampedModel):
    """A place that keeps an extra copy of every backup. Any number of them, of any type. One may also be the main storage (Platform configuration)."""

    KIND_CHOICES = [
        ("sftp", "Another server (SFTP)"),
        ("s3", "S3-compatible storage"),
        ("google_drive", "Google Drive"),
        ("local_directory", "Folder on this server"),
    ]

    name = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default="sftp")
    is_active = models.BooleanField(default=True, help_text="Untick to stop sending new copies here. Copies already there are still used for a restore.")
    directory = models.CharField(max_length=500, blank=True, help_text="Folder: a full path on this server, inside /app/backups when you use Docker Compose. SFTP: the folder on the other server, for example /backups/runcify.")
    host = models.CharField(max_length=255, blank=True, help_text="SFTP: the other server's name or IP address.")
    port = models.PositiveIntegerField(default=22, help_text="SFTP: usually 22.")
    username = models.CharField(max_length=100, blank=True, help_text="SFTP: the user to sign in as. Make one that can only write to the backup folder.")
    password = EncryptedCharField(max_length=500, blank=True, help_text="SFTP: password. Leave empty when you use a key.")
    private_key = EncryptedTextField(blank=True, help_text="SFTP: private key in OpenSSH format, without a passphrase.")
    host_key = models.TextField(blank=True, help_text="SFTP: the other server's public host key. Filled in by the first successful test; after that a different server is refused.")
    bucket = models.CharField(max_length=200, blank=True, help_text="S3: bucket name.")
    region = models.CharField(max_length=60, blank=True, help_text="S3: region, for example eu-central-1.")
    endpoint_url = models.URLField(blank=True, help_text="S3: address of the service, for anything but Amazon (Backblaze, Wasabi, MinIO ...).")
    access_key_id = models.CharField(max_length=200, blank=True, help_text="S3: access key id. Google Drive: OAuth client id.")
    secret_access_key = EncryptedCharField(max_length=500, blank=True, help_text="S3: secret access key. Google Drive: OAuth client secret.")
    refresh_token = EncryptedCharField(max_length=1000, blank=True, help_text="Google Drive: refresh token from manage.py google_drive_authorize.")
    folder_id = models.CharField(max_length=200, blank=True, help_text="Google Drive: id of the parent folder. Empty = the top of the drive.")
    last_ok_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_error = models.CharField(max_length=300, blank=True, editable=False)

    class Meta:
        ordering = ["name"]
        verbose_name = "Backup storage"

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"


def min_free_disk_percent() -> int:
    """
    PlatformConfig.min_free_disk_percent, defaulting to 15 if no
    PlatformConfig row exists yet (fresh install) -- the single
    operator-wide knob every shared-server capacity check and the
    project-quota warning task read, instead of a hardcoded number.
    """
    from branding.models import PlatformConfig

    platform = PlatformConfig.objects.first()
    return platform.min_free_disk_percent if platform else 15


class CloudProviderAccount(TimestampedModel):
    """
    Operator-owned cloud account metadata. Do not store raw API keys here;
    store a secret reference that points to environment variables, Vault,
    AWS Secrets Manager, etc. The customer UI only sees enabled regions.
    """

    PROVIDER_CHOICES = [
        ("aws_ec2", "AWS EC2"),
        ("linode", "Linode"),
        ("google_cloud", "Google Cloud"),
        ("hetzner", "Hetzner"),
        ("contabo", "Contabo"),
        ("other", "Other"),
    ]

    name = models.CharField(max_length=100, unique=True)
    provider = models.CharField(max_length=30, choices=PROVIDER_CHOICES)
    credential_secret_ref = models.CharField(
        max_length=255,
        blank=True,
        help_text="Reference to the real secret, e.g. env:AWS_PROD_CREDS or vault:path/key.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["provider", "name"]

    def __str__(self):
        return f"{self.name} ({self.get_provider_display()})"


class DeploymentRegion(TimestampedModel):
    """
    Customer-selectable deployment region. This is controlled in the Ops
    Panel and maps onto one or more active Server rows.
    """

    provider_account = models.ForeignKey(
        CloudProviderAccount,
        on_delete=models.PROTECT,
        related_name="regions",
        null=True,
        blank=True,
    )
    code = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=120)
    provider_region = models.CharField(max_length=100, blank=True)
    monthly_adjustment_cents = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["sort_order", "label"]

    def __str__(self):
        return self.label


class IntegrationCredential(TimestampedModel):
    """
    Encrypted admin-managed integration credentials for MVP/self-hosted
    installs. For larger production, prefer credential_secret_ref fields
    pointing at a dedicated secrets manager.
    """

    SERVICE_CHOICES = [
        ("github", "GitHub"),
        ("google_oauth", "Google OAuth"),
        ("stripe", "Stripe"),
        ("aws", "AWS"),
        ("linode", "Linode"),
        ("hetzner", "Hetzner"),
        ("contabo", "Contabo"),
        ("google_cloud", "Google Cloud"),
        ("google_drive", "Google Drive"),
        ("s3", "S3-compatible storage"),
        ("other", "Other"),
    ]

    service = models.CharField(max_length=40, choices=SERVICE_CHOICES)
    name = models.CharField(max_length=120)
    key = models.CharField(max_length=120)
    value = EncryptedCharField(max_length=4000)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        unique_together = [("service", "name", "key")]
        ordering = ["service", "name", "key"]

    def __str__(self):
        return f"{self.get_service_display()} / {self.name} / {self.key}"


class ServerProvisionRequest(TimestampedModel):
    """An operator's request for a new cloud server. Created in the admin; a worker fulfils it (infrastructure/cloud.py)."""

    STATUS_CHOICES = [
        ("queued", "Queued"), ("creating", "Creating"), ("booting", "Booting"), ("installing", "Installing Docker"),
        ("ready", "Ready"), ("failed", "Failed"), ("destroyed", "Destroyed"),
    ]

    account = models.ForeignKey(CloudProviderAccount, on_delete=models.PROTECT, related_name="provision_requests", limit_choices_to={"provider__in": ["linode", "hetzner", "contabo", "aws_ec2"]})
    name = models.SlugField(max_length=60, unique=True, help_text="Also the machine's label, e.g. eu-shared-2.")
    region = models.CharField(max_length=40, help_text="The provider's region id: Linode eu-central or ap-south, Hetzner fsn1, nbg1, hel1, ash or sin, AWS eu-central-1 or us-east-1.")
    region_code = models.CharField(max_length=64, blank=True, help_text="Runcify region this server belongs to (a Deployment region code). Blank uses the provider region id.")
    plan_type = models.CharField(max_length=60, default="g6-standard-2", help_text="The provider's machine type: Linode g6-standard-2 (2 vCPU, 4 GB), Hetzner cx22 (2 vCPU, 4 GB), AWS t3.medium (2 vCPU, 4 GB).")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="queued")
    detail = models.CharField(max_length=900, blank=True)
    instance_id = models.CharField(max_length=40, blank=True)
    server = models.OneToOneField(Server, on_delete=models.SET_NULL, null=True, blank=True, related_name="provision_request")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="server_requests", help_text="Set when it was bought automatically for this project's plan.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.status})"

    def set_status(self, status: str, detail: str = "") -> None:
        self.status, self.detail = status, detail
        self.save(update_fields=["status", "detail", "updated_at"])


class ServerSnapshot(TimestampedModel):
    """A whole-server image taken at the cloud provider (disk and everything on it). Made from the admin; see infrastructure/cloud.py."""

    STATUS_CHOICES = [("queued", "Queued"), ("creating", "Creating"), ("ready", "Ready"), ("failed", "Failed"), ("deleted", "Deleted")]

    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="snapshots")
    label = models.CharField(max_length=80)
    provider_ref = models.CharField(max_length=120, blank=True, help_text="The image id at Linode, Hetzner or AWS.")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="queued")
    detail = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.label} ({self.status})"


class DnsProvider(models.Model):
    """Where your platform domain's DNS lives, so the platform can point a project's address at the right server by itself. One row."""

    PROVIDERS = (("CLOUDFLARE", "Cloudflare"), ("HOSTINGER", "Hostinger"))
    provider = models.CharField(max_length=12, choices=PROVIDERS, default="CLOUDFLARE", help_text="The company where you add DNS records for your domain.")
    zone = models.CharField(max_length=150, blank=True, default="", help_text="The domain whose records are edited, for example example.com. It must contain DEFAULT_ENVIRONMENT_DOMAIN.")
    api_token = EncryptedCharField(max_length=500, blank=True, default="", help_text="Cloudflare: a token with Zone > DNS > Edit on this domain only. Hostinger: an API token.")
    enabled = models.BooleanField(default=False, help_text="On: the platform creates and removes address records for projects on their own server. Off: you add them by hand.")
    last_ok_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_error = models.CharField(max_length=300, blank=True, default="", editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "DNS settings"
        verbose_name_plural = "DNS settings"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def get_token(self) -> str:
        return self.api_token

    @property
    def has_token(self) -> bool:
        return bool(self.api_token)

    def __str__(self):
        return f"{self.get_provider_display()} DNS for {self.zone or '(no domain yet)'}"


class ManagedDnsRecord(models.Model):
    """An address record this platform created. Only these are ever changed or removed; the rest of your DNS is never touched."""

    fqdn = models.CharField(max_length=253, unique=True)
    content = models.CharField(max_length=64, help_text="The server IP address it points to.")
    environment_id = models.UUIDField(null=True, blank=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["fqdn"]

    def __str__(self):
        return f"{self.fqdn} -> {self.content}"


class EnterpriseSource(models.Model):
    """
    Where the Odoo Enterprise addons come from. Odoo publishes no Enterprise image: the addons are fetched at build time from a PRIVATE
    git repository with one branch per Odoo version (17.0, 18.0, ...), modules flat at the root, and added to the app image.
    The token is stored encrypted, never shown again, never written to a log and never put into an image. One row.
    """

    MODES = [("platform", "Our repository below, for every Odoo Enterprise project"),
             ("customer", "The customer's own repository, set in each project (we hold no Enterprise code)"),
             ("both", "Our repository below, unless the project sets its own")]
    mode = models.CharField(max_length=10, choices=MODES, default="customer", help_text="Ask Odoo whether you may host Enterprise for customers from your own copy before choosing the first or third option.")
    repo = models.CharField(max_length=200, blank=True, help_text="owner/name of the PRIVATE repository that holds the Enterprise addons, one branch per version.")
    branch_pattern = models.CharField(max_length=60, default="{version}", help_text="Branch for a version. {version} is for example 18.0.")
    token = EncryptedCharField(max_length=300, blank=True, help_text="A read-only access token for that repository (GitHub fine-grained: Contents read).")
    last_test_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_test_result = models.TextField(blank=True, editable=False)

    class Meta:
        verbose_name = "Odoo Enterprise source"
        verbose_name_plural = "Odoo Enterprise source"

    def __str__(self):
        return f"Odoo Enterprise source ({self.get_mode_display()})"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(pk=1)[0]

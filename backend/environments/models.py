from django.db import models
from encrypted_model_fields.fields import EncryptedCharField, EncryptedTextField

from core.models import TimestampedModel, WorkspaceScopedQuerySet


class EnvironmentQuerySet(WorkspaceScopedQuerySet):
    workspace_lookup = "project__workspace"

    def for_user(self, user):
        if user.is_superuser:
            return self
        return self.filter(
            models.Q(project__workspace__owner=user) | models.Q(project__members__user=user)
        ).distinct()


class Environment(TimestampedModel):
    """
    docs/dev/03-data-model.md: 2 rows (production, staging) are created at
    project-creation time. `development` rows are created on demand, one
    per branch a customer opts into -- see dev/18-development-environments.md.
    """

    KIND_CHOICES = [
        ("production", "Production"),
        ("staging", "Staging"),
        ("development", "Development"),
    ]
    STATUS_CHOICES = [
        ("provisioning", "Provisioning"),
        ("running", "Running"),
        ("stopped", "Stopped"),
        ("failed", "Failed"),
        ("deleting", "Deleting"),
        # environments/maintenance.py: a staging or development environment
        # stopped for lack of traffic. Its data is kept; Wake (or a deploy) starts it.
        ("sleeping", "Sleeping"),
        # environments/dedicated_migration_tasks.py: set for the real
        # backup -> teardown -> redeploy-on-new-server -> restore -> health
        # check window while an environment moves from shared hosting onto
        # a dedicated server a plan upgrade now requires. Reverts to
        # "running" on success, or on any failure (the environment stays
        # on its original server the whole time it's briefly reset back to
        # "running" too -- see _rollback_to_original_server).
        ("migrating", "Migrating to dedicated server"),
    ]

    project = models.ForeignKey(
        "projects.Project", on_delete=models.CASCADE, related_name="environments"
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    branch = models.CharField(max_length=255)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="provisioning")
    container_ref = models.CharField(max_length=255, blank=True)
    # environments/maintenance.py: idle detection for staging/development sleep.
    keep_awake = models.BooleanField(default=False, help_text="Never put this staging or development to sleep when it is idle.")
    last_active_at = models.DateTimeField(null=True, blank=True)
    last_net_bytes = models.BigIntegerField(default=0)
    db_ref = models.CharField(max_length=255, blank=True)
    db_url = EncryptedCharField(
        max_length=2000,
        blank=True,
        help_text="Internal app-to-database URL returned by the deployment engine.",
    )

    # docs/dev/13-infrastructure-and-placement.md: which physical/cloud
    # Server this environment's containers are scheduled onto. Set once by
    # deployment_engine.placement at project-creation time -- never chosen
    # by the customer.
    server = models.ForeignKey(
        "infrastructure.Server",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="environments",
    )

    # Staff can give one environment its own size (staff console). Empty = the plan's size.
    ram_mb_override = models.PositiveIntegerField(null=True, blank=True)
    cpu_override = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    # A staging or development is a copy of production, customers' e-mail addresses included. Until someone says otherwise it cannot send mail.
    allow_outgoing_mail = models.BooleanField(default=False, help_text="Staging and development only: let it send real e-mail and run scheduled jobs. Production always may.")

    # docs/dev/05-deployment-engine-adapter.md: the deployment lock rule --
    # two deployments must never run concurrently against one Environment.
    # A nullable timestamp doubles as a stale-lock guard (see deployment_engine/locks.py).
    deploy_lock_acquired_at = models.DateTimeField(null=True, blank=True)

    # docs/dev/06-odoo-pipeline.md: true only for the duration of a module
    # update on the Odoo pipeline; other stacks never set this.
    maintenance_mode = models.BooleanField(default=False)

    objects = EnvironmentQuerySet.as_manager()

    class Meta:
        # Not (project, kind) alone -- a project can have several
        # "development" environments (one per branch), while still only
        # ever one production and one staging. Enforcing "only one
        # non-development kind per project" happens in the view layer,
        # since that rule doesn't map to a plain DB constraint.
        unique_together = [("project", "kind", "branch")]

    def __str__(self):
        return f"{self.project} / {self.kind} ({self.branch})"


class Deployment(TimestampedModel):
    """docs/dev/03-data-model.md: append-only. A retry creates a new row."""

    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("building", "Building"),
        ("testing", "Testing"),
        ("deploying", "Deploying"),
        ("succeeded", "Succeeded"),
        ("failed", "Failed"),
        ("rolled_back", "Rolled back"),
        # environments/tasks.py's _is_superseded(): a deployment that was
        # still queued (waiting behind environment_deploy_lock, never
        # actually reached engine.deploy()) when a newer push/redeploy for
        # the same environment arrived. Rapid successive pushes used to
        # each queue a real, full build strictly behind the last -- N
        # pushes meant N real builds ran in order even though only the
        # final one's result ever mattered. Only ever applied before any
        # real engine work started; a build already in progress always
        # finishes rather than being interrupted mid-flight.
        ("cancelled", "Cancelled (superseded by a newer push)"),
    ]
    TRIGGERED_BY_CHOICES = [
        ("push", "Push"), ("manual", "Manual"), ("rollback", "Automatic rollback"),
        ("migration", "Dedicated-server migration"),
        ("commit", "Chosen commit"), ("version", "Back to an earlier version"),
    ]

    environment = models.ForeignKey(
        Environment, on_delete=models.CASCADE, related_name="deployments"
    )
    git_commit_sha = models.CharField(max_length=40)
    image_ref = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="queued")
    triggered_by = models.CharField(max_length=10, choices=TRIGGERED_BY_CHOICES)
    # docs/dev/06-odoo-pipeline.md: the targeted module list for this
    # deployment's `-u` step. Empty means "no module update forced" -- a
    # deliberate default so nobody blindly runs `-u all` on every push.
    odoo_modules = models.JSONField(default=list, blank=True)
    github_delivery_id = models.CharField(
        max_length=100,
        blank=True,
        help_text="Idempotency key for webhook retries -- see dev/05-deployment-engine-adapter.md.",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    reuse_image = models.CharField(max_length=255, blank=True)  # going back to an earlier version: its image, when the server still has it
    log_ref = models.TextField(blank=True)  # why a deploy failed: often many lines of build output
    commit_message = models.CharField(max_length=500, blank=True)
    commit_author = models.CharField(max_length=255, blank=True)
    commit_url = models.URLField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["environment", "-created_at"])]

    def __str__(self):
        return f"{self.environment} @ {self.git_commit_sha[:7]} ({self.status})"


class Domain(TimestampedModel):
    """
    docs/dev/15-custom-domains.md: an Environment has exactly one
    `default_subdomain` Domain (created at project-creation time, never
    removable) plus zero or more `custom` ones the customer adds later --
    hence a ForeignKey, not the earlier OneToOne.
    """

    KIND_CHOICES = [("default_subdomain", "Default subdomain"), ("custom", "Custom")]
    SSL_STATUS_CHOICES = [
        ("pending", "Pending"),
        ("active", "Active"),
        ("error", "Error"),
    ]
    SSL_SOURCE_CHOICES = [
        ("auto", "Automatic (Let's Encrypt)"),
        ("custom", "Customer-uploaded certificate"),
    ]

    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="domains")
    hostname = models.CharField(max_length=255, unique=True)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default="default_subdomain")
    dns_ok = models.BooleanField(default=False, help_text="Last DNS check found the name pointing at this platform.")
    dns_checked_at = models.DateTimeField(null=True, blank=True)
    dns_message = models.CharField(max_length=300, blank=True)
    ssl_status = models.CharField(max_length=20, choices=SSL_STATUS_CHOICES, default="pending")
    ssl_source = models.CharField(max_length=10, choices=SSL_SOURCE_CHOICES, default="auto")
    # docs/dev/15-custom-domains.md: only ever set for kind="custom" +
    # ssl_source="custom" -- the default subdomain and auto-issued custom
    # domains never touch these. Encrypted at rest like Secret.value.
    custom_certificate_pem = EncryptedTextField(blank=True)
    custom_private_key_pem = EncryptedTextField(blank=True)
    custom_ssl_uploaded_at = models.DateTimeField(null=True, blank=True)
    ssl_expires_at = models.DateTimeField(null=True, blank=True, help_text="When the certificate visitors get runs out (environments/certificates.py).")
    ssl_warned_days = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)

    def __str__(self):
        return self.hostname


class Secret(TimestampedModel):
    """
    Encrypted at rest per docs/dev/08-security-model.md. `value` is never
    returned in plaintext by the API except the write call that sets it --
    enforce that in the serializer, not here.
    """

    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="secrets")
    key = models.CharField(max_length=255)
    value = EncryptedCharField(max_length=2000)

    class Meta:
        unique_together = [("environment", "key")]

    def __str__(self):
        return f"{self.environment} / {self.key}"


class BackupRecord(TimestampedModel):
    KIND_CHOICES = [
        ("scheduled", "Scheduled"),
        ("pre_migration", "Pre-migration"),
        ("manual", "Manual"),
        ("imported", "Imported"),
    ]

    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="backups")
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    storage_key = models.CharField(max_length=500)  # path in the S3-compatible bucket
    size_bytes = models.BigIntegerField(default=0)
    checksum = models.CharField(max_length=128, blank=True)
    # docs/dev/16-backup-schedules.md's grandfather-father-son rotation:
    # the first kind="scheduled" backup taken in a given ISO calendar week
    # for this environment is flagged here, at creation time
    # (environments/tasks.py's run_scheduled_backups). Plan.backup_retention_weekly
    # keeps the N most recent flagged backups even after they've aged out
    # of Plan.backup_retention_daily's "most recent N, full stop" window --
    # without this flag there's no way to tell "this scheduled backup is
    # this week's designated survivor" from "just another daily one".
    is_weekly_marker = models.BooleanField(default=False)
    # Second copy in another storage (PlatformConfig.backup_copy_target), made by environments/tasks.py.
    copy_storage_key = models.CharField(max_length=500, blank=True)
    copy_target = models.CharField(max_length=30, blank=True)
    copied_at = models.DateTimeField(null=True, blank=True)
    copy_verified_at = models.DateTimeField(null=True, blank=True)
    copy_error = models.CharField(max_length=300, blank=True)
    verified_restored_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Set by the monthly restore-test procedure in dev/10-operations-runbook.md.",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.environment} backup {self.created_at:%Y-%m-%d}"


class BackupCopy(TimestampedModel):
    """One more copy of a backup, in one of the extra storages (infrastructure.BackupStorage). Made by environments/tasks.py."""

    backup = models.ForeignKey(BackupRecord, on_delete=models.CASCADE, related_name="copies")
    storage = models.ForeignKey("infrastructure.BackupStorage", on_delete=models.CASCADE, related_name="copies")
    storage_key = models.CharField(max_length=500, blank=True)
    copied_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Backup copies"
        constraints = [models.UniqueConstraint(fields=["backup", "storage"], name="uniq_backupcopy_backup_storage")]


class UptimeCheck(TimestampedModel):
    """One HTTP probe of an environment's public address (environments/monitoring.py)."""

    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="uptime_checks")
    ok = models.BooleanField()
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_ms = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=200, blank=True)

    class Meta:
        indexes = [models.Index(fields=["environment", "-created_at"])]
        ordering = ["-created_at"]


class AlertRule(TimestampedModel):
    """
    A customer-set threshold. `down` fires after `threshold` failed probes in a
    row; `cpu` and `memory` fire when usage stays at or above `threshold` percent
    for `threshold`-independent `minutes` of consecutive samples. Alerts go to
    the project's notification bell, once per incident.
    """

    METRIC_CHOICES = [("down", "Site is down"), ("cpu", "CPU percent"), ("memory", "Memory percent"), ("disk", "Disk percent"), ("response", "Response time (ms)")]

    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="alert_rules")
    metric = models.CharField(max_length=10, choices=METRIC_CHOICES)
    threshold = models.PositiveSmallIntegerField(help_text="Down: consecutive failed checks. CPU, memory, disk: percent. Response: milliseconds, average of the last 3 checks.")
    enabled = models.BooleanField(default=True)
    firing = models.BooleanField(default=False, editable=False)
    last_fired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("environment", "metric")]


class MetricSample(TimestampedModel):
    """One CPU/memory reading of a running environment, taken every minute (environments/monitoring.py)."""

    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="metric_samples")
    cpu_percent = models.FloatField()
    ram_used_mb = models.PositiveIntegerField()

    class Meta:
        indexes = [models.Index(fields=["environment", "-created_at"])]
        ordering = ["-created_at"]


class RequestStat(TimestampedModel):
    """One minute of traffic for an environment, summed from the proxy access log (environments/accesslog.py)."""

    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="request_stats")
    minute = models.DateTimeField()
    requests = models.PositiveIntegerField(default=0)
    errors = models.PositiveIntegerField(default=0)  # 5xx answers
    total_ms = models.BigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["environment", "minute"], name="uniq_requeststat_env_minute")]
        indexes = [models.Index(fields=["environment", "-minute"])]
        ordering = ["-minute"]


class RouteStat(TimestampedModel):
    """One hour of one URL path (ids folded to :id) for an environment: powers the slow-routes list."""

    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="route_stats")
    hour = models.DateTimeField()
    path = models.CharField(max_length=120)
    requests = models.PositiveIntegerField(default=0)
    total_ms = models.BigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["environment", "hour", "path"], name="uniq_routestat_env_hour_path")]
        indexes = [models.Index(fields=["environment", "-hour"])]


class LogCursor(models.Model):
    """Where the access-log reader stopped, so each run only reads new lines."""

    path = models.CharField(max_length=500, unique=True)
    inode = models.BigIntegerField(default=0)
    offset = models.BigIntegerField(default=0)


class BackupGrant(TimestampedModel):
    """Access to a project's backups for one person while the project's backups are hidden. No backup = every backup of the project; with a backup = that one only."""

    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="backup_grants")
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="backup_grants")
    backup = models.ForeignKey(BackupRecord, null=True, blank=True, on_delete=models.CASCADE, related_name="grants", help_text="Leave empty to allow every backup of the project.")
    granted_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=200, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Empty = until revoked.")
    revoked = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    @property
    def active(self) -> bool:
        from django.utils import timezone
        return not self.revoked and (self.expires_at is None or self.expires_at > timezone.now())

    def __str__(self):
        return f"{self.user} -> {self.project} ({'one backup' if self.backup_id else 'all backups'})"


class BackupAccessRequest(TimestampedModel):
    """A customer asking to see the backups of a project whose backups are hidden. Staff answer it in the admin."""

    STATUS_CHOICES = [("pending", "Waiting"), ("granted", "Access given"), ("replied", "Answered"), ("denied", "Refused")]

    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="backup_requests")
    requested_by = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="backup_requests")
    message = models.TextField(max_length=2000)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    reply = models.TextField(blank=True, max_length=3000)
    handled_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.requested_by} for {self.project} ({self.status})"

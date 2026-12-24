from django.db import models
from encrypted_model_fields.fields import EncryptedCharField, EncryptedTextField

from core.models import TimestampedModel


class BrandConfig(TimestampedModel):
    """
    docs/dev/11-branding-and-white-label.md: single row for MVP. "Runcify"
    is only this codebase's engineering codename -- what customers actually
    see is read from here at runtime via GET /api/branding/.
    """

    product_name = models.CharField(max_length=100)
    hero_title = models.CharField(max_length=200, blank=True, help_text="Home page headline. Blank uses the built-in headline.")
    hero_subtitle = models.TextField(max_length=600, blank=True, help_text="Text under the headline. Blank uses the built-in text.")
    comparison_names = models.CharField(
        max_length=200, blank=True, default="Odoo.sh, Heroku / Render, Manual VPS",
        help_text="Names of the other products in the home page comparison table, separated by commas (up to 3). The rows are edited under Comparison rows.",
    )
    # Uploaded file wins over logo_url when both are set -- logo_url stays
    # only as a fallback for operators who'd rather point at an
    # already-hosted image than upload one through Django Admin.
    logo = models.ImageField(upload_to="branding/logo/", blank=True)
    logo_url = models.URLField(blank=True)
    favicon = models.ImageField(upload_to="branding/favicon/", blank=True)
    favicon_url = models.URLField(blank=True)
    primary_color = models.CharField(max_length=7, default="#e4491b")  # hex
    support_email = models.EmailField()
    default_environment_domain = models.CharField(
        max_length=255,
        help_text="The apps.yourdomain.com suffix used for default environment hostnames.",
    )
    google_oauth_enabled = models.BooleanField(default=False)
    google_oauth_client_id = models.CharField(max_length=255, blank=True)

    # SEO -- rendered into the public marketing site's <head> by the
    # frontend from GET /api/branding/, never hardcoded in the bundle.
    seo_title = models.CharField(max_length=70, blank=True)
    seo_description = models.CharField(max_length=200, blank=True)
    seo_keywords = models.CharField(max_length=255, blank=True)
    seo_og_image = models.ImageField(upload_to="branding/og/", blank=True)
    team_kicker = models.CharField(max_length=60, blank=True, help_text="Small label above the team section title. Blank uses the built-in text.")
    team_title = models.CharField(max_length=120, blank=True, help_text="Title of the team section on the home page. Blank uses the built-in text.")
    team_intro = models.TextField(max_length=400, blank=True, help_text="Text under the team title. Blank uses the built-in text.")
    contact_kicker = models.CharField(max_length=60, blank=True, help_text="Small label above the contact section title.")
    contact_title = models.CharField(max_length=120, blank=True, help_text="Title of the contact section on the home page.")
    contact_intro = models.TextField(max_length=400, blank=True, help_text="Text under the contact title.")
    contact_response_text = models.CharField(max_length=200, blank=True, help_text="What you promise about response time, for example 'We reply within one working day'.")
    contact_enterprise_title = models.CharField(max_length=80, blank=True, help_text="Title of the third contact line (for example Enterprise and dedicated hardware).")
    contact_enterprise_text = models.CharField(max_length=240, blank=True, help_text="Text of the third contact line.")
    seo_twitter_handle = models.CharField(max_length=30, blank=True, help_text="Your X/Twitter handle without the @, used for link previews. Optional.")
    google_analytics_id = models.CharField(max_length=30, blank=True, help_text="Google Analytics 4 measurement id, like G-XXXXXXXXXX. Used on the public pages only, never in the console.")
    google_tag_manager_id = models.CharField(max_length=30, blank=True, help_text="Google Tag Manager container, like GTM-XXXXXXX. Public pages only.")
    meta_pixel_id = models.CharField(max_length=30, blank=True, help_text="Meta (Facebook) pixel id, digits only. Public pages only.")
    google_site_verification = models.CharField(max_length=120, blank=True, help_text="Google Search Console, HTML file check: the name of the file it gives you, like google1234567890abcdef.html. The file is served for you.")
    bing_site_verification = models.CharField(max_length=120, blank=True, help_text="Bing Webmaster Tools, XML file check: the code inside the BingSiteAuth.xml it gives you. The file is served for you.")
    footer_tagline = models.TextField(max_length=300, blank=True, help_text="Short text under the logo in the page footer. Blank uses the built-in text.")
    copyright_name = models.CharField(max_length=100, blank=True, help_text="Name shown after the copyright sign in the footer. Blank uses the product name.")

    # Real, operator-editable legal content (Markdown-ish plain text,
    # rendered as paragraphs by the frontend) -- these used to be a
    # hardcoded "Terms of service (coming soon)" / "Privacy policy (coming
    # soon)" label with no page behind it at all, per docs/dev/11-branding-
    # and-white-label.md's rule that everything customer-facing should
    # come from here at runtime, not be hardcoded. Seeded with a generic
    # SaaS-boilerplate starting point in the initial migration -- an
    # operator running this for real should have their own counsel review
    # and replace it, but launching with an honest baseline beats a dead
    # "coming soon" link.
    terms_of_service = models.TextField(blank=True)
    privacy_policy = models.TextField(blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.product_name

    def save(self, *args, **kwargs):
        # Single-row table for MVP -- see docs/dev/11-branding-and-white-label.md.
        self.pk = self.pk or "00000000-0000-0000-0000-000000000001"
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Brand configuration"
        verbose_name_plural = "Brand configuration"


class SocialLink(TimestampedModel):
    """Footer social/profile links -- shown on the public marketing site."""

    PLATFORM_CHOICES = [
        ("linkedin", "LinkedIn"),
        ("github", "GitHub"),
        ("facebook", "Facebook"),
        ("x", "X (Twitter)"),
        ("instagram", "Instagram"),
        ("youtube", "YouTube"),
        ("other", "Other"),
    ]

    platform = models.CharField(max_length=20, choices=PLATFORM_CHOICES)
    label = models.CharField(max_length=100, blank=True, help_text="Optional override for the link text; defaults to the platform name.")
    url = models.URLField()
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["sort_order", "platform"]

    def __str__(self):
        return self.label or self.get_platform_display()


class TeamMember(TimestampedModel):
    """Public "team" section on the marketing site, managed from the Ops Panel."""

    name = models.CharField(max_length=120)
    role_title = models.CharField(max_length=120, blank=True)
    photo = models.ImageField(upload_to="branding/team/", blank=True)
    bio = models.TextField(blank=True)
    linkedin_url = models.URLField(blank=True)
    github_url = models.URLField(blank=True)
    portfolio_url = models.URLField(blank=True, help_text="Personal site, portfolio, or any other link.")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class ContactMessage(TimestampedModel):
    """
    Every public-website contact-form submission, persisted regardless of
    whether the notification email succeeds -- so a message is never lost
    just because support_email/EmailConfig isn't set up yet. Viewed and
    triaged from the Ops Panel.
    """

    name = models.CharField(max_length=120)
    email = models.EmailField()
    message = models.TextField()
    handled_at = models.DateTimeField(null=True, blank=True)
    notified = models.BooleanField(default=False, help_text="Whether the notification email to support_email was sent successfully.")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} <{self.email}>"


class StackConfig(TimestampedModel):
    """
    Ops Panel controlled stack catalog. This is how you decide which
    stacks/versions are visible on the customer deploy form without editing
    frontend code for every rollout.
    """

    STACK_CHOICES = [
        ("odoo", "Odoo"),
        ("node", "Node.js"),
        ("python_django", "Django"),
        ("python_fastapi", "FastAPI"),
        ("python_flask", "Flask"),
        ("dockerfile", "Dockerfile"),
    ]

    stack = models.CharField(max_length=20, choices=STACK_CHOICES, unique=True)
    label = models.CharField(max_length=100)
    subtitle = models.CharField(max_length=160, blank=True)
    versions = models.JSONField(default=list, blank=True)
    allowed_database_keys = models.JSONField(
        default=list,
        blank=True,
        help_text="Database option keys this stack may use. Empty means use each DatabaseOption.supported_stacks.",
    )
    default_database_key = models.CharField(
        max_length=40,
        blank=True,
        help_text="Default database key for new projects on this stack. Odoo should be postgres.",
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)
    logo = models.ImageField(upload_to="branding/stacks/", blank=True, help_text="Your own picture for this stack. Empty keeps the built-in icon.")
    staff_only = models.BooleanField(default=False, help_text="Only staff can create projects with this stack. Useful while you try it out.")
    regions = models.ManyToManyField("infrastructure.DeploymentRegion", blank=True, related_name="stacks", help_text="Where this stack can run. Empty = every region.")
    template_repo = models.CharField(
        max_length=255,
        blank=True,
        help_text=(
            "owner/repo of a real GitHub repo marked \"Template repository\" in its own "
            "Settings, used by CreateProjectPage's \"Create a new repository\" -> \"Start from "
            "a template\" flow (github_integration.client.create_repo_from_template calls "
            "GitHub's /generate endpoint, which 404s against a repo that isn't a real, "
            "existing template). Leave blank to hide that option for this stack -- don't "
            "point it at a repo you haven't actually created and marked as a template."
        ),
    )

    class Meta:
        ordering = ["sort_order", "label"]

    def __str__(self):
        return self.label


class SourceStack(TimestampedModel):
    """
    A stack made from the operator's own source code: your product, which customers extend with their repository. The platform builds your
    repository's Dockerfile once per version, then builds each project on top of it: the customer's code is copied into `addons_path`.
    """

    key = models.SlugField(max_length=40, unique=True, help_text="Short name in lower case. Cannot be changed later.")
    label = models.CharField(max_length=100, help_text="The name customers see.")
    subtitle = models.CharField(max_length=160, blank=True)
    logo = models.ImageField(upload_to="branding/stacks/", blank=True)
    repo_full_name = models.CharField(max_length=200, help_text="owner/name on GitHub. May be private. It needs a Dockerfile that starts your product.")
    token = EncryptedCharField(max_length=300, blank=True, help_text="A GitHub token that can read that repository. Empty for a public one. Customers never see it.")
    versions = models.JSONField(default=dict, help_text='Versions customers can choose, each with its branch: {"2.0": "release-2.0", "1.0": "main"}')
    dockerfile_path = models.CharField(max_length=200, default="Dockerfile")
    addons_path = models.CharField(max_length=200, default="/app/addons", help_text="Folder in your image where the customer's own code goes.")
    app_port = models.PositiveIntegerField(default=8000, help_text="The port your product listens on.")
    health_check_path = models.CharField(max_length=200, default="/")
    database = models.CharField(max_length=20, default="postgres", help_text="postgres, mysql, mariadb, mongodb, valkey or none. Your product reads DATABASE_URL.")
    staff_only = models.BooleanField(default=True, help_text="Only staff can create projects with it. Untick when it is ready for customers.")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["sort_order", "label"]
        verbose_name = "Own-source stack"

    def __str__(self):
        return self.label

    @property
    def version_names(self) -> list[str]:
        """Newest first (the database does not keep the order they were typed in)."""
        import re

        return sorted(self.versions or {}, key=lambda v: [int(n) for n in re.findall(r"\d+", v)], reverse=True)

    def clean(self):
        import re

        from django.core.exceptions import ValidationError

        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", self.repo_full_name or ""):
            raise ValidationError({"repo_full_name": "Use owner/name."})
        ok = isinstance(self.versions, dict) and self.versions and all(
            isinstance(b, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/@+-]{0,199}", b) and ".." not in b and re.fullmatch(r"[A-Za-z0-9._-]{1,30}", v) for v, b in self.versions.items())
        if not ok:
            raise ValidationError({"versions": 'Give at least one version with its branch, for example {"1.0": "main"}.'})
        if not re.fullmatch(r"/[A-Za-z0-9._/-]+", self.addons_path or "") or ".." in self.addons_path:
            raise ValidationError({"addons_path": "Use a full path such as /app/addons."})
        if self.database not in ("none", "postgres", "mysql", "mariadb", "mongodb", "valkey"):
            raise ValidationError({"database": "Use postgres, mysql, mariadb, mongodb, valkey or none."})


class DatabaseOption(TimestampedModel):
    """
    Operator-controlled free/open-source database catalog for project
    creation. Managed/cloud-only databases are intentionally excluded from
    the built-in list; customers can still connect those externally with
    environment variables.
    """

    DATABASE_CHOICES = [
        ("none", "No database"),
        ("postgres", "PostgreSQL"),
        ("mysql", "MySQL"),
        ("mariadb", "MariaDB"),
        ("mongodb", "MongoDB Community"),
        ("valkey", "Valkey"),
        ("redis", "Redis"),
        ("minio", "MinIO / S3-compatible object storage"),
        ("external", "External database via environment variables"),
    ]

    key = models.CharField(max_length=40, choices=DATABASE_CHOICES, unique=True)
    label = models.CharField(max_length=100)
    description = models.CharField(max_length=180, blank=True)
    supported_stacks = models.JSONField(
        default=list,
        blank=True,
        help_text="Stack keys this option appears for. Empty means all stacks.",
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["sort_order", "label"]

    def __str__(self):
        return self.label


class PlatformConfig(TimestampedModel):
    """
    Operator-owned global platform switches. Keep secrets in environment
    variables or a real secrets store; this table stores non-secret choices
    that the Ops Panel can safely display and edit.
    """

    staging_sleep_hours = models.PositiveSmallIntegerField(
        default=24,
        help_text="Staging and development environments with no network traffic for this many hours are put to sleep. 0 turns sleeping off.",
    )

    min_staging_ram_mb = models.PositiveIntegerField(default=256, help_text="Sizing rules: no plan may give a staging less RAM than this (MB).")
    min_staging_cpu = models.DecimalField(max_digits=3, decimal_places=2, default=0.20, help_text="Sizing rules: the least CPU a staging may get (cores).")
    min_production_ram_mb = models.PositiveIntegerField(default=512, help_text="Sizing rules: no plan may give production less RAM than this (MB).")
    min_production_cpu = models.DecimalField(max_digits=3, decimal_places=2, default=0.50, help_text="Sizing rules: the least CPU production may get (cores).")

    DEPLOYMENT_MODE_CHOICES = [
        ("single_docker_host", "Single Docker host"),
        ("regional_docker_hosts", "Regional Docker hosts"),
        ("dedicated_customer_hosts", "Dedicated customer hosts"),
    ]
    PAYMENT_PROVIDER_CHOICES = [
        ("stripe", "Stripe"),
        ("manual", "Manual/offline"),
    ]
    BACKUP_TARGET_CHOICES = [
        ("s3", "S3-compatible storage"),
        ("local_directory", "Local directory"),
        ("google_drive", "Google Drive"),
    ]
    DEVELOPMENT_DATABASE_CHOICES = [
        ("separate_empty", "Separate empty database per development branch"),
        ("none", "No built-in database for development branches"),
        ("copy_from_source", "Copy source branch data into development branches"),
    ]

    deployment_mode = models.CharField(max_length=40, choices=DEPLOYMENT_MODE_CHOICES, default="single_docker_host")
    payment_provider = models.CharField(max_length=30, choices=PAYMENT_PROVIDER_CHOICES, default="stripe")
    payment_public_label = models.CharField(max_length=100, default="Credit/debit card")
    currency_code = models.CharField(max_length=3, default="USD")
    trial_days = models.PositiveSmallIntegerField(
        default=7, help_text="How long a new project's free trial lasts before payment is required."
    )
    max_trial_projects = models.PositiveSmallIntegerField(default=3, help_text="Most projects one customer may have on a free trial at the same time. 0 = no limit.")
    require_verified_email = models.BooleanField(default=True, help_text="Customers confirm their e-mail address before they can create a project. Has no effect until e-mail sending is set up.")
    trial_grace_days = models.PositiveSmallIntegerField(default=7, help_text="Days a stopped project keeps its data after its trial ran out. Then its apps and databases are removed.")
    suspend_after_days = models.PositiveSmallIntegerField(default=14, help_text="Days after a failed payment before the project is stopped. Its data is kept.")
    reminder_days = models.CharField(max_length=60, default="14,7,3,1", help_text="Days before a trial ends on which the customer is reminded, separated by commas.")
    auto_buy_dedicated_servers = models.BooleanField(
        "Buy dedicated servers automatically", default=False,
        help_text="This spends your money. When a customer pays for a plan with its own server, it is ordered at your cloud provider and the project starts on it. When the project is deleted, the server is deleted too. Off: you add the server by hand first.",
    )
    max_auto_servers = models.PositiveSmallIntegerField("Most servers bought automatically", default=5, help_text="Never more than this many at the same time. Above it, customers cannot start on such a plan and you get an e-mail.")
    unpaid_start_days = models.PositiveSmallIntegerField(default=7, help_text="A project on a plan without a free trial that nobody pays for is removed after this many days. 0 = never.")
    max_import_gb = models.PositiveSmallIntegerField(default=20, help_text="The biggest database file a customer may upload, in GB (1 to 50).")
    server_alert_percent = models.PositiveSmallIntegerField(default=90, help_text="Staff get an e-mail when a server's CPU, memory or disk stays above this percentage for 15 minutes. 0 = off.")
    ticket_autoclose_days = models.PositiveSmallIntegerField(default=7, help_text="Close an answered support ticket after this many days without a reply. 0 = never.")
    deleted_backup_days = models.PositiveSmallIntegerField(default=30, help_text="Days the backups of a deleted project are kept, in case it was a mistake. Then they are removed from every storage. 0 = keep them.")
    backups_enabled = models.BooleanField(default=True)
    main_backup_storage = models.ForeignKey(
        "infrastructure.BackupStorage", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Keep backups in one of your own Backup storages (this is how to use SFTP). Empty = use the backup target below.",
    )
    backup_target = models.CharField(max_length=30, choices=BACKUP_TARGET_CHOICES, default="local_directory")
    backup_local_directory = models.CharField(max_length=500, blank=True)
    # A second copy of every backup in a different place, so losing one storage does not lose the backups.
    backup_copy_target = models.CharField(
        max_length=30, blank=True, choices=BACKUP_TARGET_CHOICES,
        help_text="Leave empty for no second copy. Must differ from the main backup target.",
    )
    backup_copy_local_directory = models.CharField(max_length=500, blank=True)
    backup_times_utc = models.JSONField(default=list, blank=True)
    customer_downloads_enabled = models.BooleanField(default=True)
    staging_restore_enabled = models.BooleanField(default=True)
    development_database_mode = models.CharField(
        max_length=30,
        choices=DEVELOPMENT_DATABASE_CHOICES,
        default="separate_empty",
        help_text="Controls DB provisioning behavior for new development branches.",
    )
    # Backs up Runcify's OWN operational database (every account, project,
    # subscription, billing record) -- distinct from everything above,
    # which is all about backing up *customer* environments. Before this
    # was added, nothing backed up the platform's own database at all: if
    # its disk died, the whole business's records were gone, not just one
    # customer's app data. Uses the same backup_target/backup_local_directory
    # storage choice above.
    self_backup_enabled = models.BooleanField(
        default=True, help_text="Back up Runcify's own database (not customer environments) on a schedule."
    )
    self_backup_retention_count = models.PositiveSmallIntegerField(
        default=14, help_text="Keep this many most-recent platform-database backups; older ones are deleted."
    )
    # infrastructure/models.py's Server.available_disk_gb() and
    # infrastructure/tasks.py's check_storage_capacity: a shared server
    # used to have no reserved headroom at all -- capacity checks only
    # ever asked "does this fit right now," happily approving a new
    # project, staging environment, storage add-on, or plan upgrade that
    # would leave a server at 100% full. This is the single operator-wide
    # knob for how much of every shared server's disk must always stay
    # free; also the threshold a project's own storage_gb + extra_storage_gb
    # quota is compared against to warn that project's owner before they
    # actually run out. 0 disables both the reservation and the warning.
    # Backup retention rules (what the plan's daily/weekly counts do not cover)
    manual_backup_retention_days = models.PositiveSmallIntegerField(default=30, help_text="How many days a backup the customer took by hand is kept. 0 = keep until it is deleted by hand.")
    safety_backup_retention_days = models.PositiveSmallIntegerField(default=7, help_text="How many days the safety backups are kept (the one taken before a migration, restore or import). 0 = keep until deleted by hand.")
    delete_expired_backups = models.BooleanField(default=True, help_text="Remove backups when their days are up (once a day). Untick to keep every backup until someone deletes it; storage then keeps growing.")
    min_free_disk_percent = models.PositiveSmallIntegerField(
        default=15,
        help_text=(
            "Always keep at least this % of a shared server's disk free -- blocks new projects, staging/dev "
            "environments, storage add-ons, and plan upgrades that would leave less than this free. Also used "
            "to warn a project's owner once their own usage crosses this close to their plan's storage quota."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "Platform configuration"

    def save(self, *args, **kwargs):
        self.pk = self.pk or "00000000-0000-0000-0000-000000000002"
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Platform configuration"
        verbose_name_plural = "Platform configuration"


class EmailConfig(TimestampedModel):
    """
    Single operator-owned outbound email configuration for customer
    verification, password reset, invites, and billing notifications.

    "gmail"/"outlook"/"ses"/"azure" are SMTP-shaped (an app password or an
    SMTP-AUTH mailbox on that provider). "gmail_oauth"/"microsoft_oauth"
    instead call that provider's real HTTP API (Gmail API / Microsoft
    Graph) authenticated via an OAuth app registered in Google Cloud
    Console / Azure Portal -- see branding/email_delivery.py.
    """

    PROVIDER_CHOICES = [
        ("custom_smtp", "Custom SMTP"),
        ("gmail", "Gmail / Google Workspace (SMTP, app password)"),
        ("gmail_oauth", "Gmail API (Google Cloud Console OAuth app)"),
        ("outlook", "Outlook / Microsoft 365 (SMTP)"),
        ("microsoft_oauth", "Microsoft Graph (Azure Portal OAuth app)"),
        ("ses", "Amazon SES SMTP"),
        ("azure", "Azure Communication Services SMTP"),
        ("console", "Console only"),
    ]
    SECURITY_CHOICES = [
        ("starttls", "STARTTLS"),
        ("ssl", "SSL/TLS"),
        ("none", "None"),
    ]

    provider = models.CharField(max_length=30, choices=PROVIDER_CHOICES, default="custom_smtp")
    enabled = models.BooleanField(default=False)
    from_name = models.CharField(max_length=100, default="Runcify")
    from_email = models.EmailField(default="no-reply@example.com")
    reply_to_email = models.EmailField(blank=True)

    # SMTP-shaped providers.
    host = models.CharField(max_length=255, blank=True)
    port = models.PositiveIntegerField(default=587)
    security = models.CharField(max_length=10, choices=SECURITY_CHOICES, default="starttls")
    username = models.CharField(max_length=255, blank=True)
    password = EncryptedCharField(max_length=500, blank=True)
    timeout_seconds = models.PositiveSmallIntegerField(default=20)

    # gmail_oauth / microsoft_oauth: an OAuth app's credentials plus a
    # long-lived refresh token obtained once via that provider's consent
    # screen (Google Cloud Console "OAuth client ID" / Azure Portal "App
    # registration"). Every send exchanges the refresh token for a fresh
    # access token -- nothing long-lived beyond the refresh token itself
    # is stored.
    oauth_client_id = models.CharField(max_length=255, blank=True)
    oauth_client_secret = EncryptedCharField(max_length=500, blank=True)
    oauth_refresh_token = EncryptedTextField(blank=True)
    oauth_tenant_id = models.CharField(
        max_length=255, blank=True,
        help_text="microsoft_oauth only: the Azure AD tenant ID (or 'common') the app is registered under.",
    )

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "Email configuration"

    def save(self, *args, **kwargs):
        self.pk = self.pk or "00000000-0000-0000-0000-000000000003"
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Email configuration"
        verbose_name_plural = "Email configuration"


class PlatformBackupRecord(TimestampedModel):
    """
    One real backup of Runcify's own operational database -- see
    PlatformConfig.self_backup_enabled and branding/platform_backup.py.
    Deliberately its own model, not environments.BackupRecord: that model
    is foreign-keyed to a customer Environment, and this backup has
    nothing to do with any one customer -- it's the whole platform's data.
    """

    storage_key = models.CharField(max_length=500)
    size_bytes = models.BigIntegerField(default=0)
    checksum = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Platform backup {self.created_at:%Y-%m-%d %H:%M}"


class FaqItem(TimestampedModel):
    """A question on the home page. With none active, the built-in questions are shown."""

    question = models.CharField(max_length=250)
    answer = models.TextField(max_length=2000)
    sort_order = models.PositiveSmallIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "created_at"]

    def __str__(self):
        return self.question


class HelpArticle(TimestampedModel):
    """A page of your own under Help. Shown before the built-in topics."""

    title = models.CharField(max_length=120)
    slug = models.SlugField(max_length=80, unique=True, help_text="The link: /help#this-word.")
    body = models.TextField(max_length=20000, help_text="Plain text. An empty line starts a new paragraph, a line starting with # is a heading, with - a list item. `code`, **bold** and [link](https://...) work too.")
    sort_order = models.PositiveSmallIntegerField(default=100)
    is_active = models.BooleanField("Published", default=True)

    class Meta:
        ordering = ["sort_order", "title"]

    def __str__(self):
        return self.title


class PageSeo(TimestampedModel):
    """Title and description of one public page, for search engines and shared links. A page without one uses the general SEO text."""

    PATH_CHOICES = [("/", "Home"), ("/signup", "Sign up"), ("/login", "Sign in"), ("/help", "Help"), ("/terms", "Terms"), ("/privacy", "Privacy")]

    path = models.CharField(max_length=40, choices=PATH_CHOICES, unique=True)
    title = models.CharField(max_length=70)
    description = models.CharField(max_length=200, blank=True)
    hide_from_search = models.BooleanField(default=False, help_text="Asks search engines not to list this page, and leaves it out of the sitemap.")

    class Meta:
        verbose_name = verbose_name_plural = "Page SEO"
        ordering = ["path"]

    def __str__(self):
        return self.get_path_display()


class FeatureCard(TimestampedModel):
    """A feature card in the home page grid. With none active, the built-in cards are shown."""

    ICON_CHOICES = [(k, k.title()) for k in ["git", "backup", "terminal", "globe", "shield", "rocket", "server", "gauge", "database", "users", "lock", "layers", "sparkles"]]

    title = models.CharField(max_length=120)
    text = models.TextField(max_length=600)
    icon = models.CharField(max_length=20, choices=ICON_CHOICES, default="sparkles")
    tags = models.CharField(max_length=250, blank=True, help_text="Small labels under the text, separated by commas. Optional.")
    wide = models.BooleanField(default=False, help_text="Takes two columns. Use for one or two cards.")
    sort_order = models.PositiveSmallIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "created_at"]

    def __str__(self):
        return self.title


class ComparisonRow(TimestampedModel):
    """A row of the home page comparison table. Cells: 'yes' shows a tick, 'no' a cross, anything else is shown as text.
    With no active rows the whole table is hidden. Be fair and accurate about other products: you are responsible for these claims."""

    feature = models.CharField(max_length=120)
    detail = models.CharField(max_length=240, blank=True)
    ours = models.CharField(max_length=60, default="yes", help_text="Your product: yes, no, or a short text.")
    other_1 = models.CharField(max_length=60, blank=True, help_text="First product named in Brand config > Comparison names.")
    other_2 = models.CharField(max_length=60, blank=True)
    other_3 = models.CharField(max_length=60, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "created_at"]

    def __str__(self):
        return self.feature


class FooterLink(TimestampedModel):
    """A link in the public page footer. With none active, the built-in footer columns are shown. Group them by the column title you type."""

    group = models.CharField(max_length=40, default="Resources", help_text="The column title, for example Product, Developers, Company. Links with the same title share a column.")
    label = models.CharField(max_length=80)
    url = models.CharField(max_length=500, help_text="A full address (https://...), a page on this site (/terms) or a section (#pricing).")
    new_tab = models.BooleanField(default=False, help_text="Open in a new tab. Use for other websites.")
    sort_order = models.PositiveSmallIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["group", "sort_order", "label"]

    def __str__(self):
        return f"{self.group}: {self.label}"

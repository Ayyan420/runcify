from django.conf import settings
from django.db import models
from encrypted_model_fields.fields import EncryptedCharField

from core.models import SoftDeleteModel, SoftDeleteQuerySet, TimestampedModel, WorkspaceScopedQuerySet


class ProjectQuerySet(SoftDeleteQuerySet, WorkspaceScopedQuerySet):
    workspace_lookup = "workspace"

    def for_user(self, user):
        if user.is_superuser:
            return self
        return self.filter(
            models.Q(workspace__owner=user) | models.Q(members__user=user)
        ).distinct()


class Project(SoftDeleteModel):
    """docs/dev/03-data-model.md: Project entity."""

    STACK_CHOICES = [
        ("odoo", "Odoo"),
        ("node", "Node.js"),
        ("python_django", "Django"),
        ("python_fastapi", "FastAPI"),
        ("python_flask", "Flask"),
        ("dockerfile", "Dockerfile"),
    ]

    workspace = models.ForeignKey(
        "workspaces.Workspace", on_delete=models.CASCADE, related_name="projects"
    )
    name = models.CharField(max_length=255)
    stack = models.CharField(max_length=20, choices=STACK_CHOICES)
    stack_version = models.CharField(max_length=20, blank=True)
    backups_open = models.BooleanField(
        default=True,
        help_text="Untick to hide this project's backups from its whole team, the owner included. A person can then ask for access, and you answer in Backup access requests. Staff always see backups. New projects start open.",
    )
    staging_prefix = models.CharField(max_length=20, blank=True, default="", help_text="The word in the free address of this project's staging environments: my-shop-<word>.apps.example.com. Blank means staging. Only the owner or an admin changes it (Settings).")
    restrict_staging = models.BooleanField(default=False, help_text="When on, only the people the Owner chose (Team, Staging access) can deploy, rebuild, wake or create staging and development environments. Off: every member whose role can deploy may.")
    pin_base_image = models.BooleanField(default=False, help_text="Rebuilds keep using the base image already on the server instead of pulling the newest patched one for the same version.")
    EDITION_CHOICES = [("community", "Community"), ("enterprise", "Enterprise")]
    edition = models.CharField(max_length=12, choices=EDITION_CHOICES, default="community", help_text="Odoo only. Enterprise adds the Enterprise addons to the app when it is built.")
    enterprise_repo = models.CharField(max_length=200, blank=True, help_text="Odoo Enterprise only: the customer's OWN private repository with the Enterprise addons (owner/name). Used only when the platform allows it.")
    enterprise_branch = models.CharField(max_length=100, blank=True, help_text="Branch of that repository. Blank means the Odoo version, for example 18.0.")
    region_code = models.CharField(max_length=64, blank=True, default="", editable=False, help_text="The region chosen at creation, used until the project has a server.")
    source_stack = models.ForeignKey("branding.SourceStack", null=True, blank=True, on_delete=models.PROTECT, related_name="projects", help_text="Set for a project built on one of your own-source stacks.")
    enterprise_token = EncryptedCharField(max_length=300, blank=True, default="")
    database = models.CharField(
        max_length=40,
        default="postgres",
        help_text="Selected built-in database option, or none/external when the app uses environment variables.",
    )
    # deployment_engine/coolify_engine.py's _ensure_project(): the Coolify
    # "Project" this Runcify project's environments are grouped under, so
    # Coolify's own dashboard shows one folder per customer project
    # (production/staging/dev environments inside it) instead of every
    # application on the platform sitting in one flat list. Created lazily
    # on this project's first deploy after the field was added -- blank
    # here means "not created yet", not "no deployment engine in use".
    deployment_project_ref = models.CharField(max_length=255, blank=True)

    objects = ProjectQuerySet.as_manager()

    def __str__(self):
        return self.name


class GitHubInstallation(TimestampedModel):
    """
    docs/dev/03-data-model.md + docs/dev/03-data-model.md's "Creating a new
    repo" note: 1:1 with Project for MVP.
    """

    REPO_SOURCE_CHOICES = [("imported", "Imported"), ("generated", "Generated")]

    project = models.OneToOneField(
        Project, on_delete=models.CASCADE, related_name="github_installation"
    )
    installation_id = models.CharField(max_length=100)
    repo_full_name = models.CharField(max_length=255)
    default_branch = models.CharField(max_length=100, default="main")
    repo_source = models.CharField(
        max_length=20, choices=REPO_SOURCE_CHOICES, default="imported"
    )
    webhook_secret = EncryptedCharField(max_length=255, blank=True, default="")  # encrypted at rest
    last_webhook_at = models.DateTimeField(null=True, blank=True, help_text="When GitHub last told us about a push to this repository.")

    def __str__(self):
        return self.repo_full_name


class ProjectRuntimeConfig(TimestampedModel):
    """
    Per-project deployment settings. Stack detection can suggest these,
    but the customer/operator must be able to correct them because real
    repos vary: monorepos, custom build commands, Django migrations,
    worker processes, Odoo addon paths, and Dockerfile locations.
    """

    ODOO_UPDATE_POLICY_CHOICES = [
        ("changed_modules", "Update changed modules only"),
        ("manual", "Manual module list"),
        ("none", "Do not run module updates"),
    ]

    project = models.OneToOneField(Project, on_delete=models.CASCADE, related_name="runtime_config")
    root_directory = models.CharField(max_length=255, blank=True)
    install_command = models.CharField(max_length=500, blank=True)
    build_command = models.CharField(max_length=500, blank=True)
    start_command = models.CharField(max_length=500, blank=True)
    output_directory = models.CharField(max_length=255, blank=True)
    app_port = models.PositiveIntegerField(default=8000)
    health_check_path = models.CharField(max_length=255, default="/")
    migration_command = models.CharField(max_length=500, blank=True)
    worker_command = models.CharField(max_length=500, blank=True)
    scheduler_command = models.CharField(max_length=500, blank=True)
    dockerfile_path = models.CharField(max_length=255, default="Dockerfile")
    build_context = models.CharField(max_length=255, default=".")
    odoo_addons_paths = models.JSONField(default=list, blank=True)
    odoo_filestore_path = models.CharField(max_length=255, default="/var/lib/odoo/filestore")
    odoo_update_policy = models.CharField(max_length=30, choices=ODOO_UPDATE_POLICY_CHOICES, default="changed_modules")
    odoo_modules = models.JSONField(default=list, blank=True)
    # deployment_engine/coolify_engine.py's CoolifyEngine.neutralize(): for
    # a non-Odoo (postgres/mysql/mariadb) project, Runcify has no generic
    # way to know which columns of an arbitrary customer schema hold real
    # PII/secrets, so it neutralizes nothing there by default (see
    # adapter.py's DeploymentEngine.neutralize docstring). This is an
    # explicit customer opt-in: raw SQL (e.g. UPDATE users SET email =
    # ... , phone = NULL;) run against staging/development's database
    # immediately after a real production snapshot is restored into it,
    # never against production. Blank means "nothing configured" -- no
    # scrubbing happens, same as before this field existed.
    staging_scrub_sql = models.TextField(blank=True)

    def __str__(self):
        return f"{self.project} runtime"


class CustomRole(TimestampedModel):
    """A named role a workspace owner builds on one of the built-in roles ("Contractor" = developer without production, "Accountant" = billing viewer).
    A member keeps the built-in role underneath (so every permission check works unchanged); this adds the name and the production switch."""

    BASE_CHOICES = [("admin", "Admin"), ("developer", "Developer"), ("tester", "Tester"), ("billing_viewer", "Billing viewer")]

    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE, related_name="custom_roles")
    name = models.CharField(max_length=40)
    base_role = models.CharField(max_length=20, choices=BASE_CHOICES, default="developer")
    production_access = models.BooleanField(default=True, help_text="Untick to keep this role away from production: no deploys, shell or restores there.")
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["workspace", "name"], name="unique_role_name_per_workspace")]

    def __str__(self):
        return f"{self.name} (on {self.base_role})"


class ProjectMember(TimestampedModel):
    ROLE_CHOICES = [
        ("owner", "Owner"),
        ("manager", "Manager"),
        ("admin", "Admin"),
        ("developer", "Developer"),
        ("tester", "Tester"),
        ("billing_viewer", "Billing viewer"),
        ("viewer", "Viewer"),
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="project_memberships")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    custom_role = models.ForeignKey(CustomRole, null=True, blank=True, on_delete=models.SET_NULL, related_name="members", help_text="When set, this person has that named role; role above is its built-in base.")
    github_username = models.CharField(max_length=39, blank=True, default="", help_text="Set when the person was also invited to the project's GitHub repository.")
    github_state = models.CharField(
        max_length=10, blank=True, default="",
        choices=[("", "Not on GitHub"), ("invited", "Invited on GitHub"), ("added", "Has access on GitHub"), ("failed", "GitHub failed")],
        help_text="What was last done for this person on GitHub. GitHub emails them an invitation to accept; we cannot see whether they did.",
    )

    class Meta:
        unique_together = [("project", "user")]

    def __str__(self):
        return f"{self.user} on {self.project} ({self.role})"


class ProjectInvitation(TimestampedModel):
    ROLE_CHOICES = ProjectMember.ROLE_CHOICES

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField()
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sent_project_invitations")
    token = models.CharField(max_length=64, unique=True)
    github_username = models.CharField(max_length=39, blank=True, default="", help_text="Optional: also invite this GitHub user to the project's repository when they join.")
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("project", "email")]

    def __str__(self):
        return f"{self.email} invited to {self.project} as {self.role}"


class StagingAccess(TimestampedModel):
    """A person the Owner allowed to change staging and development environments, when the project limits it (Project.restrict_staging)."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="staging_access")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "user"], name="unique_staging_access")]

    def __str__(self):
        return f"{self.user_id} may change staging of {self.project_id}"

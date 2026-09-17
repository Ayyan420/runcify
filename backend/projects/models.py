from django.conf import settings
from django.db import models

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
    webhook_secret = models.CharField(max_length=255)  # TODO: encrypt at rest, see security model doc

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


class ProjectMember(TimestampedModel):
    ROLE_CHOICES = [
        ("owner", "Owner"),
        ("admin", "Admin"),
        ("developer", "Developer"),
        ("tester", "Tester"),
        ("billing_viewer", "Billing viewer"),
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="project_memberships")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)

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
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("project", "email")]

    def __str__(self):
        return f"{self.email} invited to {self.project} as {self.role}"

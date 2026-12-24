import secrets

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from billing.models import Plan, Subscription
from billing.serializers import SubscriptionSerializer, costs_money
from branding.models import DatabaseOption, PlatformConfig, SourceStack, StackConfig
from infrastructure import dedicated
from deployment_engine.placement import NoCapacityAvailable, select_server_for_environment
from environments.models import Environment, Domain
from environments.odoo_config import normalize_odoo_version
from environments.tasks import trigger_deployment
from github_integration.client import GitHubIntegrationError, add_deploy_key, branch_head, create_branch_from_source
from infrastructure.models import DeploymentRegion
from projects.models import GitHubInstallation, Project, ProjectInvitation, ProjectMember, ProjectRuntimeConfig

# branding.PlatformConfig.trial_days is the real, admin-editable source of
# truth (Ops Panel -> Platform configuration -> Payments) -- this was a
# hardcoded 30 that PlatformConfig.trial_days never actually fed into, so
# changing the admin field silently did nothing to real signups.
DEFAULT_TRIAL_DAYS = 7


def trial_days() -> int:
    platform = PlatformConfig.objects.first()
    return platform.trial_days if platform else DEFAULT_TRIAL_DAYS


def runtime_defaults_for_stack(stack):
    defaults = {
        "root_directory": "",
        "install_command": "",
        "build_command": "",
        "start_command": "",
        "output_directory": "",
        "app_port": 8000,
        "health_check_path": "/",
        "migration_command": "",
        "worker_command": "",
        "scheduler_command": "",
        "dockerfile_path": "Dockerfile",
        "build_context": ".",
        "odoo_addons_paths": [],
        "odoo_filestore_path": "/var/lib/odoo/filestore",
        "odoo_update_policy": "changed_modules",
        "odoo_modules": [],
    }
    if stack == "node":
        defaults.update(install_command="npm install", build_command="npm run build", start_command="npm start", app_port=3000)
    # docs/dev/05-deployment-engine-adapter.md: python_django/fastapi/flask
    # deliberately do NOT set install_command, unlike node above. Nixpacks'
    # Python provider needs its own "setup" phase (create a venv) paired
    # with its "install" phase (activate it, then pip install) -- supplying
    # only a bare `pip install -r requirements.txt` override replaces the
    # whole install phase but leaves the setup phase a no-op, so `pip`
    # never gets created and the build fails with "pip: command not
    # found." Leaving install_command blank lets nixpacks generate both
    # phases together correctly. Only surfaced by a real Django/Flask
    # deploy; nixpacks' Node provider has no equivalent two-phase
    # requirement, which is why the same pattern for "node" above is fine.
    elif stack == "python_django":
        defaults.update(start_command="gunicorn config.wsgi:application --bind 0.0.0.0:$PORT", migration_command="python manage.py migrate", app_port=8000)
    elif stack == "python_fastapi":
        defaults.update(start_command="uvicorn main:app --host 0.0.0.0 --port $PORT", app_port=8000)
    elif stack == "python_flask":
        defaults.update(start_command="gunicorn app:app --bind 0.0.0.0:$PORT", app_port=8000)
    elif stack == "odoo":
        defaults.update(app_port=8069, health_check_path="/web/health", odoo_addons_paths=["addons"], odoo_update_policy="changed_modules")
    return defaults


class ProjectRuntimeConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectRuntimeConfig
        fields = [
            "root_directory", "install_command", "build_command", "start_command",
            "output_directory", "app_port", "health_check_path", "migration_command",
            "worker_command", "scheduler_command", "dockerfile_path", "build_context",
            "odoo_addons_paths", "odoo_filestore_path", "odoo_update_policy", "odoo_modules",
        ]

    def validate_health_check_path(self, value):
        value = value.strip() or "/"
        if not value.startswith("/"):
            raise serializers.ValidationError("Health check path must start with '/'.")
        return value

    def validate_app_port(self, value):
        if value < 1 or value > 65535:
            raise serializers.ValidationError("Port must be between 1 and 65535.")
        return value

    def validate_odoo_addons_paths(self, value):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise serializers.ValidationError("Odoo addon paths must be a list of strings.")
        return [item.strip() for item in value if item.strip()]

    def validate_odoo_filestore_path(self, value):
        value = value.strip() or "/var/lib/odoo/filestore"
        if not value.startswith("/"):
            raise serializers.ValidationError("Odoo filestore path must be absolute.")
        return value

    def validate_odoo_modules(self, value):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise serializers.ValidationError("Odoo modules must be a list of strings.")
        return [item.strip() for item in value if item.strip()]


class GitHubInstallationSerializer(serializers.ModelSerializer):
    class Meta:
        model = GitHubInstallation
        fields = ["repo_full_name", "default_branch", "repo_source"]
        read_only_fields = fields


class ProjectListSerializer(serializers.ModelSerializer):
    subscription = SubscriptionSerializer(read_only=True)
    runtime_config = ProjectRuntimeConfigSerializer(read_only=True)
    current_user_role = serializers.SerializerMethodField()
    github_repo_full_name = serializers.SerializerMethodField()
    github_repo_url = serializers.SerializerMethodField()
    stack_label = serializers.CharField(source="source_stack.label", read_only=True, default="")
    server_setup = serializers.SerializerMethodField(help_text='"" or, while its own server is being made, "preparing" or "delayed".')

    def get_server_setup(self, obj):
        return dedicated.progress(obj)

    class Meta:
        model = Project
        fields = [
            "id", "name", "stack", "stack_label", "stack_version", "edition", "database", "created_at", "subscription",
            "runtime_config", "current_user_role", "github_repo_full_name", "github_repo_url", "server_setup",
        ]
        read_only_fields = fields

    def get_current_user_role(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return None
        if user.is_superuser or obj.workspace.owner_id == user.id:
            return "owner"
        member = obj.members.filter(user=user).first()
        return member.role if member else None

    def get_github_repo_full_name(self, obj):
        gh = getattr(obj, "github_installation", None)
        return gh.repo_full_name if gh else ""

    def get_github_repo_url(self, obj):
        gh = getattr(obj, "github_installation", None)
        if not gh or gh.repo_full_name.startswith("pending/"):
            return ""
        return f"https://github.com/{gh.repo_full_name}"


class ProjectMemberSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    name = serializers.CharField(source="user.full_name", read_only=True)
    avatar = serializers.SerializerMethodField()
    custom_role_id = serializers.UUIDField(read_only=True, allow_null=True)
    custom_role_name = serializers.CharField(source="custom_role.name", read_only=True, default="")

    class Meta:
        model = ProjectMember
        fields = ["id", "email", "name", "avatar", "role", "created_at", "github_username", "github_state", "custom_role_id", "custom_role_name"]
        read_only_fields = fields


    def get_avatar(self, obj):
        from accounts.avatars import data_url

        return data_url(obj.user)


class ProjectInvitationSerializer(serializers.ModelSerializer):
    invited_by_email = serializers.EmailField(source="invited_by.email", read_only=True)

    class Meta:
        model = ProjectInvitation
        fields = ["id", "email", "role", "invited_by_email", "expires_at", "accepted_at", "created_at", "github_username"]
        read_only_fields = fields


class ProjectInvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=[choice for choice in ProjectInvitation.ROLE_CHOICES if choice[0] != "owner"])
    github_username = serializers.CharField(required=False, allow_blank=True, max_length=39)

    def validate_github_username(self, value):
        from github_integration.client import valid_username

        value = (value or "").strip().lstrip("@")
        if value and not valid_username(value):
            raise serializers.ValidationError("That is not a valid GitHub username.")
        return value

    def create(self, validated_data):
        project = self.context["project"]
        user = self.context["request"].user
        invitation, _created = ProjectInvitation.objects.update_or_create(
            project=project,
            email=validated_data["email"].lower(),
            defaults={
                "role": validated_data["role"],
                "invited_by": user,
                "token": secrets.token_urlsafe(32),
                "expires_at": timezone.now() + timezone.timedelta(days=14),
                "accepted_at": None,
                "github_username": validated_data.get("github_username", ""),
            },
        )
        return invitation


must_pay = costs_money


def trial_limit() -> int:
    from branding.models import PlatformConfig

    platform = PlatformConfig.objects.first()
    return platform.max_trial_projects if platform else 3


class ProjectCreateSerializer(serializers.Serializer):
    """
    docs/dev/04-api-reference.md: POST /projects/ -- "plan validation
    happens server-side ... reject with a 400 if not, never rely on the
    frontend having enforced this."
    """

    name = serializers.CharField(max_length=255)
    stack = serializers.ChoiceField(choices=Project.STACK_CHOICES)
    stack_version = serializers.CharField(required=False, allow_blank=True, default="")
    plan_id = serializers.UUIDField()
    billing_period = serializers.ChoiceField(choices=Subscription.BILLING_PERIOD_CHOICES)
    start_trial = serializers.BooleanField(default=True)
    installation_id = serializers.CharField()
    repo_full_name = serializers.CharField()
    default_branch = serializers.CharField(default="main")
    database = serializers.CharField(required=False, allow_blank=True, default="")
    runtime_config = ProjectRuntimeConfigSerializer(required=False)
    region = serializers.CharField(required=False, allow_blank=True, default="")
    staging_branch = serializers.CharField(required=False, allow_blank=True)
    staging_branches = serializers.ListField(
        child=serializers.CharField(max_length=255),
        required=False,
        allow_empty=True,
    )
    repo_source = serializers.ChoiceField(
        choices=GitHubInstallation.REPO_SOURCE_CHOICES, default="imported"
    )
    edition = serializers.ChoiceField(choices=Project.EDITION_CHOICES, default="community")
    enterprise_confirmed = serializers.BooleanField(required=False, default=False)
    enterprise_repo = serializers.CharField(required=False, allow_blank=True, default="", max_length=200)
    enterprise_branch = serializers.CharField(required=False, allow_blank=True, default="", max_length=100)
    enterprise_token = serializers.CharField(required=False, allow_blank=True, default="", max_length=300, write_only=True)

    def to_internal_value(self, data):
        # One of the operator's own products (branding.SourceStack) comes as stack "source:<key>". For the platform it is a Dockerfile app with another base.
        source = str(data.get("stack") or "")
        if not source.startswith("source:"):
            return super().to_internal_value(data)
        user = getattr(self.context.get("request"), "user", None)
        found = SourceStack.objects.filter(key=source[7:], is_active=True).first()
        if not found or (found.staff_only and not getattr(user, "is_staff", False)):
            raise serializers.ValidationError({"stack": ["This stack is not available."]})
        version = str(data.get("stack_version") or next(iter(found.version_names), ""))
        if version not in (found.versions or {}):
            raise serializers.ValidationError({"stack_version": ["This version is not available."]})
        runtime = {"root_directory": (data.get("runtime_config") or {}).get("root_directory", ""), "app_port": found.app_port, "health_check_path": found.health_check_path}
        value = super().to_internal_value({**data, "stack": "dockerfile", "stack_version": version, "database": found.database, "runtime_config": runtime})
        value["source_stack"] = found
        return value

    def _check_stack(self, stack_config, data):
        user = getattr(self.context.get("request"), "user", None)
        if stack_config and stack_config.staff_only and not getattr(user, "is_staff", False) and not data.get("source_stack"):
            raise serializers.ValidationError({"stack": "This stack is not available."})
        if stack_config and not data.get("source_stack") and stack_config.regions.exists():
            allowed = list(stack_config.regions.filter(is_active=True).values_list("code", flat=True))
            if data.get("region") and data["region"] not in allowed:
                raise serializers.ValidationError({"region": f"{stack_config.label} does not run in that region. Choose another one."})
            if not data.get("region") and allowed:
                data["region"] = allowed[0]

    def validate(self, data):
        # ProjectListCreateView.get_serializer_context() sets this to
        # request.user.owned_workspaces.first(), which is None for a user
        # who owns no workspace -- letting that reach Project.objects.create()
        # raised a raw, unhandled IntegrityError ("null value in column
        # workspace_id") instead of a clean 400. Only surfaced by calling
        # this endpoint as a user/service account with zero owned
        # workspaces (normal signup always creates one, so this guards an
        # edge case rather than the common path).
        if not self.context.get("workspace"):
            raise serializers.ValidationError({"workspace": "You need to own a workspace before creating a project."})
        from accounts import emailverify

        person = getattr(self.context.get("request"), "user", None)
        if person and emailverify.must_confirm(person):
            raise serializers.ValidationError({"email": ["Confirm your e-mail address first: open the link we sent you, or ask for a new one at the top of the page."]})
        from github_integration import access
        from github_integration.views import SAFE_REPO

        if not data["installation_id"].startswith("manual-"):  # those never reach GitHub
            user = getattr(self.context.get("request"), "user", None)
            if not SAFE_REPO.match(data["repo_full_name"]) or not user or not access.may_use(user, data["installation_id"], data["repo_full_name"]):
                raise serializers.ValidationError({"repo_full_name": ["GitHub did not confirm that you may use this repository. Press Refresh from GitHub, then choose it again."]})
        try:
            plan = Plan.objects.get(id=data["plan_id"], is_active=True)
        except Plan.DoesNotExist:
            raise serializers.ValidationError({"plan_id": "Unknown or inactive plan."})
        if plan.staff_only and not (person and person.is_staff):
            raise serializers.ValidationError({"plan_id": "Unknown or inactive plan."})
        if data.get("start_trial") and not dedicated.trial_allowed(plan):
            raise serializers.ValidationError({"start_trial": "This plan has no free trial: it must be paid first."})
        owner = self.context["workspace"].owner
        if data.get("start_trial") and must_pay(plan) and not owner.is_staff:
            limit = trial_limit()
            running = Subscription.objects.filter(status="trialing", project__workspace__owner=owner, project__deleted_at__isnull=True).count()
            if limit and running >= limit:
                raise serializers.ValidationError({"start_trial": f"You already have {running} projects on a free trial, the most allowed at once. Pay for one of them first, or start this one without a trial."})
        if plan.regions.exists() and data.get("region") and not plan.regions.filter(code=data["region"]).exists():
            raise serializers.ValidationError({"region": "This plan is not sold in that region. Choose another region or plan."})
        if not plan.meets_minimum_for(data["stack"]):
            raise serializers.ValidationError(
                {"plan_id": f"This plan does not meet the minimum resources for {data['stack']}."}
            )
        stack_config = StackConfig.objects.filter(stack=data["stack"], is_active=True).first()
        self._check_stack(stack_config, data)
        default_database = (
            stack_config.default_database_key
            if stack_config and stack_config.default_database_key
            else ("postgres" if data["stack"] == "odoo" else "none")
        )
        database = (data.get("database") or default_database).strip()
        if data["stack"] == "odoo":
            database = "postgres"
            data["stack_version"] = normalize_odoo_version(data.get("stack_version") or "17")
        if data["edition"] == "enterprise":
            from infrastructure import enterprise

            if data["stack"] != "odoo":
                raise serializers.ValidationError({"edition": "Only Odoo has an Enterprise edition."})
            if not data["enterprise_confirmed"]:
                raise serializers.ValidationError({"enterprise_confirmed": "Confirm that you hold an Odoo Enterprise subscription."})
            avail = enterprise.availability()
            own = bool(data["enterprise_repo"] and data["enterprise_token"])
            if own and not avail["own_allowed"]:
                raise serializers.ValidationError({"enterprise_repo": "This platform does not accept your own Enterprise repository."})
            if not own and not avail["platform"]:
                raise serializers.ValidationError({"edition": "Odoo Enterprise is not available here yet." + (" Add your own Enterprise repository and token." if avail["own_allowed"] else " Ask the operator to set it up.")})
            if own and not enterprise.SAFE_REPO.match(data["enterprise_repo"]):
                raise serializers.ValidationError({"enterprise_repo": "Use owner/name."})
        if not data.get("source_stack") and stack_config and stack_config.allowed_database_keys and database not in stack_config.allowed_database_keys:
            raise serializers.ValidationError({"database": "This database option is not available for the selected stack."})
        active_options = DatabaseOption.objects.filter(is_active=True)
        if active_options.exists() and not data.get("source_stack"):
            option = active_options.filter(key=database).first()
            if not option:
                raise serializers.ValidationError({"database": "This database option is not available."})
            supported = option.supported_stacks or []
            if supported and data["stack"] not in supported:
                raise serializers.ValidationError({"database": "This database option is not available for the selected stack."})
        elif database not in {"none", "postgres", "mysql", "mariadb", "mongodb", "valkey", "minio", "external"}:
            raise serializers.ValidationError({"database": "This database option is not available."})
        staging_branches = data.get("staging_branches")
        if staging_branches is None:
            legacy_branch = data.get("staging_branch", "").strip()
            staging_branches = [legacy_branch] if legacy_branch else []
        staging_branches = [branch.strip() for branch in staging_branches if branch.strip()]
        if len(staging_branches) > plan.included_staging_count:
            extra_requested = len(staging_branches) - plan.included_staging_count
            if extra_requested > 3:
                raise serializers.ValidationError(
                    {"staging_branches": "Select at most 3 paid extra staging environments during first deploy."}
                )
        if len(set(staging_branches)) != len(staging_branches):
            raise serializers.ValidationError({"staging_branches": "Staging branch names must be unique."})
        region = data.get("region", "").strip()
        if region and not DeploymentRegion.objects.filter(code=region, is_active=True).exists():
            raise serializers.ValidationError({"region": "Unknown or inactive deployment region."})
        data["region"] = region
        data["database"] = database
        data["staging_branches"] = staging_branches
        data["plan"] = plan
        return data

    def create(self, validated_data):
        # Every row created here (Project, GitHubInstallation, Subscription,
        # 2x Environment, 2x Domain) must succeed together or not at all --
        # a hostname collision partway through must not leave an orphan
        # Project with no Domain. See docs/dev/03-data-model.md's
        # multi-tenant/consistency expectations.
        with transaction.atomic():
            workspace = self.context["workspace"]

            project = Project.objects.create(
                workspace=workspace,
                name=validated_data["name"],
                stack=validated_data["stack"],
                stack_version=validated_data.get("stack_version", ""),
                database=validated_data["database"],
                source_stack=validated_data.get("source_stack"),
                edition=validated_data["edition"],
                enterprise_repo=validated_data["enterprise_repo"] if validated_data["edition"] == "enterprise" else "",
                enterprise_branch=validated_data["enterprise_branch"] if validated_data["edition"] == "enterprise" else "",
                enterprise_token=validated_data["enterprise_token"] if validated_data["edition"] == "enterprise" else "",
            )
            runtime_data = runtime_defaults_for_stack(project.stack)
            runtime_data.update(validated_data.get("runtime_config") or {})
            ProjectRuntimeConfig.objects.create(project=project, **runtime_data)

            GitHubInstallation.objects.create(
                project=project,
                installation_id=validated_data["installation_id"],
                repo_full_name=validated_data["repo_full_name"],
                default_branch=validated_data["default_branch"],
                repo_source=validated_data["repo_source"],
                webhook_secret="",  # set once the real GitHub webhook is registered
            )

            # docs/dev/18-development-environments.md's "a staging/dev
            # environment always tracks a real git branch" rule applies at
            # first deploy too, not just to staging environments added
            # later (environments/views.py's ProjectStagingEnvironmentCreateView
            # already does this) -- otherwise the environment references a
            # branch that was never actually pushed to GitHub.
            installation_id = validated_data["installation_id"]
            if not installation_id.startswith("manual-"):
                if settings.COOLIFY_DEPLOY_PUBLIC_KEY:
                    # docs/install/04-deployment-engine-setup.md: without
                    # this, CoolifyEngine can only git-clone repos the
                    # customer made public -- see coolify_engine.py's
                    # git_repository/private_key_uuid handling.
                    try:
                        add_deploy_key(
                            installation_id=installation_id,
                            repo_full_name=validated_data["repo_full_name"],
                            public_key=settings.COOLIFY_DEPLOY_PUBLIC_KEY,
                            title="runcify-coolify-deploy-key",
                        )
                    except GitHubIntegrationError as exc:
                        raise serializers.ValidationError({"repo_full_name": [f"Could not register deploy key: {exc}"]})
                for branch in validated_data["staging_branches"]:
                    try:
                        create_branch_from_source(
                            installation_id=installation_id,
                            repo_full_name=validated_data["repo_full_name"],
                            source_branch=validated_data["default_branch"],
                            new_branch=branch,
                        )
                    except GitHubIntegrationError as exc:
                        if "already exists" not in str(exc):
                            raise serializers.ValidationError({"staging_branches": [str(exc)]})

            Subscription.objects.create(
                project=project,
                plan=validated_data["plan"],
                billing_period=validated_data["billing_period"],
                status="trialing" if validated_data["start_trial"] else "awaiting_payment" if must_pay(validated_data["plan"]) else "active",
                trial_ends_at=timezone.now() + timezone.timedelta(days=trial_days())
                if validated_data["start_trial"]
                else None,
                extra_staging_count=max(0, len(validated_data["staging_branches"]) - validated_data["plan"].included_staging_count),
            )
            ProjectMember.objects.create(project=project, user=workspace.owner, role="owner")

            plan = validated_data["plan"]
            requested_region = validated_data.get("region") or None
            try:
                production_server = select_server_for_environment(workspace, plan, "production", requested_region)
                staging_servers = [
                    select_server_for_environment(workspace, plan, "staging", requested_region)
                    for _branch in validated_data["staging_branches"]
                ]
            except NoCapacityAvailable as exc:
                region = dedicated.sellable_region(plan, requested_region) if project.subscription.status == "awaiting_payment" else None
                production_server, staging_servers = None, [None] * len(validated_data["staging_branches"])
                if region:  # its own server is bought when this project is paid (infrastructure/dedicated.py)
                    requested_region = region.code
                else:
                    raise serializers.ValidationError({"plan_id": [str(exc)]})
                # docs/dev/13-infrastructure-and-placement.md: fail the
                # whole creation cleanly (transaction rolls back) rather
                # than leaving a Project with nowhere to actually run.
                # List-wrapped to match the error shape DRF produces for
                # validate()-time errors -- this one is raised during
                # create() (post-validation), which DRF does NOT run
                # through its usual list-normalization, so a plain string
                # here would silently produce a different error shape for
                # the same field on the same endpoint.
            project.region_code = requested_region or ""
            project.save(update_fields=["region_code"])

            production = Environment.objects.create(
                project=project, kind="production", branch=validated_data["default_branch"],
                server=production_server,
            )
            staging_envs = [
                Environment.objects.create(
                    project=project,
                    kind="staging",
                    branch=branch,
                    server=staging_servers[index],
                )
                for index, branch in enumerate(validated_data["staging_branches"])
            ]

            brand_domain = self.context.get("default_environment_domain", "apps.example.com")
            from projects import addresses

            Domain.objects.create(environment=production, hostname=addresses.unique_hostname(addresses.label_for(project, "production"), brand_domain))
            for index, staging in enumerate(staging_envs, start=1):
                Domain.objects.create(environment=staging, hostname=addresses.unique_hostname(addresses.label_for(project, "staging", index=index), brand_domain))

            # Without this, a brand-new environment sits in "provisioning"
            # forever: nothing else ever deploys it. transaction.on_commit
            # defers it until this whole project actually exists in the DB
            # -- calling trigger_deployment() (which enqueues a Celery
            # task) from inside the still-open transaction would race the
            # worker against our own commit.
            #
            # For a real (non-"manual-") GitHub installation, resolve each
            # environment's branch to its actual current HEAD first -- a
            # real deployment engine (CoolifyEngine) does a real git fetch
            # of the given sha and 128s ("not our ref") on the all-zero
            # placeholder FakeEngine never validated. Only surfaced by a
            # real first deploy at project creation; every other trigger
            # site (manual redeploy, GitHub webhook) already carries or
            # resolves a real sha -- see environments/views.py's
            # EnvironmentDeployView, which hit and fixed the identical bug
            # for the redeploy button.
            if project.subscription.status == "awaiting_payment":
                return project  # nothing is built before the first payment (billing/tasks.py starts it then)
            for env in [production, *staging_envs]:
                commit_sha, commit_message, commit_author, commit_url = "0" * 40, "", "", ""
                if not installation_id.startswith("manual-"):
                    try:
                        head = branch_head(
                            installation_id=installation_id,
                            repo_full_name=validated_data["repo_full_name"],
                            branch=env.branch,
                        )
                        commit_sha, commit_message, commit_author, commit_url = (
                            head["sha"], head["message"], head["author"], head["url"],
                        )
                    except GitHubIntegrationError:
                        # Branch may not exist yet on GitHub at the instant
                        # of creation (e.g. a fresh new_branch push still
                        # propagating) -- fall back to the placeholder
                        # rather than failing project creation outright;
                        # the environment just stays in "provisioning"
                        # until a real push/redeploy gives it a real sha.
                        pass
                transaction.on_commit(
                    lambda env=env, commit_sha=commit_sha, commit_message=commit_message,
                    commit_author=commit_author, commit_url=commit_url: trigger_deployment(
                        env, commit_sha=commit_sha, triggered_by="manual",
                        commit_message=commit_message, commit_author=commit_author, commit_url=commit_url,
                    )
                )

            return project

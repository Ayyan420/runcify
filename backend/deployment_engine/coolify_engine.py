"""
Coolify-backed deployment engine.

The customer-facing platform talks only to deployment_engine.adapter. This
module translates Runcify's project/environment/runtime models into Coolify's
HTTP API shape: application create/update, environment-variable sync, deploy,
start/stop, inspect, and delete.
"""

import base64
import json
import posixpath
import secrets
import shlex
import subprocess
import time
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlparse

import requests
from decouple import config

from deployment_engine.adapter import (
    DeploymentHandle,
    DeploymentStillBuilding,
    EnvironmentMetrics,
    EnvironmentStatus,
    LogLine,
    MetricPoint,
    ShellResult,
    ShellTarget,
    SlowRoute,
)
from deployment_engine.database_backups import dump_database, restore_database, run_sql
from deployment_engine.loki import LokiClient, LokiUnavailable
from deployment_engine.prometheus import PrometheusClient


class CoolifyConfigurationError(RuntimeError):
    pass


class CoolifyAPIError(RuntimeError):
    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def _with_leading_slash(path: str) -> str:
    path = path.strip()
    return path if path.startswith("/") else f"/{path}"


def _clean_slug(value: str) -> str:
    chars = []
    for char in value.lower():
        chars.append(char if char.isalnum() else "-")
    slug = "".join(chars).strip("-")
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug[:48] or "app"


def _memory_limit(environment) -> str:
    subscription = getattr(environment.project, "subscription", None)
    plan = getattr(subscription, "plan", None)
    if not plan:
        return ""
    ram = plan.production_ram_mb if environment.kind == "production" else plan.staging_ram_mb
    # billing.Subscription.extra_ram_gb: a real, billed add-on
    # (billing/tasks.py's nightly overage billing charges for it every
    # period) that this container's actual resource limit never reflected
    # -- a customer (or operator, via Django Admin) could have extra RAM
    # billed for months without their container ever actually getting it.
    # Applies to production only, matching how extra_staging_count is also
    # a production-tier concept.
    if environment.kind == "production" and getattr(subscription, "extra_ram_gb", 0):
        ram += subscription.extra_ram_gb * 1024
    return f"{ram}m"


def _cpu_limit(environment) -> str:
    plan = getattr(getattr(environment.project, "subscription", None), "plan", None)
    if not plan:
        return ""
    cpu = plan.production_cpu if environment.kind == "production" else plan.staging_cpu
    return str(Decimal(cpu).normalize())


class CoolifyEngine:
    def __init__(self):
        raw_base_url = config("COOLIFY_API_URL", default="").strip().rstrip("/")
        self.base_url = raw_base_url[:-7] if raw_base_url.endswith("/api/v1") else raw_base_url
        self.token = config("COOLIFY_API_TOKEN", default="").strip()
        self.default_server_uuid = config("COOLIFY_SERVER_UUID", default="").strip()
        self.timeout = config("COOLIFY_API_TIMEOUT_SECONDS", default=30, cast=int)
        self.exec_enabled = config("COOLIFY_EXEC_ENABLED", default=False, cast=bool)
        # docs/install/04-deployment-engine-setup.md: the private half is
        # registered in Coolify's security/keys and its public half is
        # added (projects/serializers.py, github_integration.add_deploy_key)
        # as a read-only deploy key on each customer repo -- without this,
        # only repos the customer made public could be git-cloned.
        self.deploy_private_key_uuid = config("COOLIFY_DEPLOY_PRIVATE_KEY_UUID", default="").strip()

    def _require_config(self):
        missing = []
        if not self.base_url:
            missing.append("COOLIFY_API_URL")
        if not self.token:
            missing.append("COOLIFY_API_TOKEN")
        if missing:
            raise CoolifyConfigurationError(f"Coolify is not configured: set {', '.join(missing)}.")

    def _headers(self):
        return {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}

    def _request(self, method: str, path: str, *, json=None, params=None):
        self._require_config()
        url = f"{self.base_url}/api/v1{path}"
        try:
            res = requests.request(
                method,
                url,
                headers=self._headers(),
                json=json,
                params=params,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise CoolifyAPIError(f"Coolify request failed: {exc}") from exc

        if 200 <= res.status_code < 300:
            if not res.content:
                return {}
            try:
                return res.json()
            except ValueError:
                return {"raw": res.text}

        try:
            body = res.json()
        except ValueError:
            body = {"message": res.text}
        message = body.get("message") or body.get("error") or str(body)
        raise CoolifyAPIError(f"Coolify {method} {path} failed ({res.status_code}): {message}", res.status_code)

    def _execute_application_command(self, environment, command: str) -> ShellResult:
        runner = getattr(getattr(environment, "server", None), "command_runner", "disabled")
        if runner == "ssh_docker":
            return self._execute_via_ssh_docker(environment, command)
        if runner == "local_docker":
            return self._execute_via_local_docker(environment, command)
        if runner != "coolify_api" and not self.exec_enabled:
            raise CoolifyConfigurationError(
                "No internal command runner is configured for this server. In Django Admin set "
                "Server.command_runner to SSH + Docker CLI, Local Docker CLI (if Coolify runs on "
                "this same host), or Coolify API after verifying your Coolify version actually "
                "supports /applications/{uuid}/execute -- confirmed absent in Coolify 4.3.18."
            )
        if not environment.container_ref:
            raise CoolifyConfigurationError("Deploy this environment before running container commands.")
        result = self._request("POST", f"/applications/{environment.container_ref}/execute", json={"command": command})
        output = result.get("output") or result.get("stdout") or result.get("message") or result.get("raw") or ""
        raw_exit = result.get("exit_code", result.get("exitCode", 0))
        try:
            exit_code = int(raw_exit)
        except (TypeError, ValueError):
            exit_code = 0
        return ShellResult(output=str(output), exit_code=exit_code)

    def _execute_via_ssh_docker(self, environment, command: str) -> ShellResult:
        server = getattr(environment, "server", None)
        if not server:
            raise CoolifyConfigurationError("This environment is not assigned to a server.")
        if not server.ssh_user or not server.ssh_key_path:
            raise CoolifyConfigurationError("Set Server.ssh_user and Server.ssh_key_path for SSH + Docker command execution.")

        label = f"runcify.environment_id={environment.id}"
        remote = (
            f"container=$(docker ps --filter {shlex.quote('label=' + label)} --format {{{{.ID}}}} | head -n 1); "
            "test -n \"$container\" || { echo 'Runcify container not found by label' >&2; exit 127; }; "
            f"docker exec -i \"$container\" sh -lc {shlex.quote(command)}"
        )
        completed = subprocess.run(
            [
                "ssh",
                "-i",
                server.ssh_key_path,
                "-p",
                str(server.ssh_port),
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=accept-new",
                f"{server.ssh_user}@{server.hostname_or_ip}",
                remote,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        output = completed.stdout.decode("utf-8", errors="replace")
        stderr = completed.stderr.decode("utf-8", errors="replace").strip()
        if stderr:
            output = f"{output}\n{stderr}".strip()
        return ShellResult(output=output, exit_code=completed.returncode)

    def _execute_via_local_docker(self, environment, command: str) -> ShellResult:
        """
        Coolify's application command-execution REST endpoint doesn't
        exist in 4.3.18 (every plausible path 404s against a real
        instance) -- this is the real, working alternative for a Coolify
        install that happens to share this Docker host with the Runcify
        worker, execing directly via the local Docker CLI the same way
        shell_target() already does for the interactive Shell tab.
        """
        container_name = self._resolve_running_container_name(environment)
        completed = subprocess.run(
            ["docker", "exec", container_name, "bash", "-lc", command],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        output = completed.stdout.decode("utf-8", errors="replace")
        stderr = completed.stderr.decode("utf-8", errors="replace").strip()
        if stderr:
            output = f"{output}\n{stderr}".strip()
        return ShellResult(output=output, exit_code=completed.returncode)

    def _server_uuid(self, environment) -> str:
        server = getattr(environment, "server", None)
        server_ref = getattr(server, "deployment_engine_ref", "") if server else ""
        value = server_ref or self.default_server_uuid
        if not value:
            raise CoolifyConfigurationError(
                "No Coolify server UUID configured. Set Server.deployment_engine_ref in Django Admin or COOLIFY_SERVER_UUID."
            )
        return value

    def _runtime(self, environment):
        runtime = getattr(environment.project, "runtime_config", None)
        if runtime:
            return runtime
        from projects.serializers import runtime_defaults_for_stack

        defaults = runtime_defaults_for_stack(environment.project.stack)

        class RuntimeDefaults:
            pass

        runtime = RuntimeDefaults()
        for key, value in defaults.items():
            setattr(runtime, key, value)
        return runtime

    def _domains(self, environment) -> str:
        domains = list(environment.domains.values_list("hostname", flat=True))
        return ",".join(f"https://{domain}" for domain in domains)

    def _build_pack(self, environment, runtime) -> str:
        # docs/dev/06-odoo-pipeline.md: a real Odoo deploy is always a
        # base-image-plus-addons Docker build, never nixpacks -- nixpacks
        # has no language detection that could make sense of an
        # addons-only repo (no package.json/requirements.txt at the repo
        # root by design). Only surfaced by attempting a real Odoo deploy;
        # every other test used stack="node"/"dockerfile" directly.
        if environment.project.stack in ("dockerfile", "odoo"):
            return "dockerfile"
        if runtime.output_directory and not runtime.start_command:
            return "static"
        return "nixpacks"

    def _ensure_project(self, project) -> str:
        """
        Every Runcify Project gets its own Coolify Project, created on
        first deploy, instead of every customer's every environment
        sharing the one platform-wide project this engine used to point
        at unconditionally (COOLIFY_PROJECT_UUID). Purely organizational:
        Coolify's own dashboard now shows one folder per customer project
        (with production/staging/dev environments inside it) instead of a
        single flat list of every application on the platform. Does not
        change network isolation between environments -- see
        _ensure_environment and _application_payload's server/network
        handling, which are unaffected by this.
        """
        if project.deployment_project_ref:
            return project.deployment_project_ref
        name = _clean_slug(f"{project.name}-{str(project.id)[:8]}")
        created = self._request("POST", "/projects", json={"name": name, "description": f"Runcify project {project.id}"})
        project_uuid = created.get("uuid") if isinstance(created, dict) else ""
        if not project_uuid:
            raise CoolifyAPIError("Coolify project create response did not include uuid.")
        project.deployment_project_ref = project_uuid
        project.save(update_fields=["deployment_project_ref"])
        return project_uuid

    def _ensure_environment(self, coolify_project_uuid: str, kind: str) -> str:
        """
        Within one Coolify project, group by Runcify's own environment
        kind (production/staging/development) rather than one Coolify
        environment per individual staging/dev branch -- keeps a project
        with several staging environments or dev branches from exploding
        into dozens of Coolify environments, while still separating them
        from production in Coolify's own UI. Creating a Coolify project
        auto-creates one default "production" environment already, so
        that case is just found, never re-created.
        """
        detail = self._request("GET", f"/projects/{coolify_project_uuid}")
        for env in detail.get("environments") or []:
            if env.get("name") == kind:
                return env["uuid"]
        created = self._request("POST", f"/projects/{coolify_project_uuid}/environments", json={"name": kind})
        env_uuid = created.get("uuid") if isinstance(created, dict) else ""
        if not env_uuid:
            raise CoolifyAPIError("Coolify environment create response did not include uuid.")
        return env_uuid

    def _application_payload(self, environment, commit_sha: str) -> dict:
        runtime = self._runtime(environment)
        gh = getattr(environment.project, "github_installation", None)
        if not gh or gh.installation_id.startswith("manual-"):
            raise CoolifyConfigurationError("Connect a real GitHub repository before deploying with Coolify.")

        # Public-repo form works with no auth; a private repo needs the
        # SSH form + a private_key_uuid Coolify already holds the matching
        # public half's deploy key for (see __init__ + add_deploy_key call
        # at project creation) -- the HTTPS form 128s on git clone for any
        # private repo since Coolify's public API sends no credentials.
        if self.deploy_private_key_uuid:
            git_repository = f"git@github.com:{gh.repo_full_name}.git"
        else:
            git_repository = f"https://github.com/{gh.repo_full_name}"

        project_uuid = self._ensure_project(environment.project)
        payload = {
            "project_uuid": project_uuid,
            "server_uuid": self._server_uuid(environment),
            "environment_uuid": self._ensure_environment(project_uuid, environment.kind),
            "git_repository": git_repository,
            "git_branch": environment.branch,
            "git_commit_sha": commit_sha,
            "build_pack": self._build_pack(environment, runtime),
            "name": _clean_slug(f"{environment.project.name}-{environment.kind}-{environment.branch}"),
            "description": f"Runcify {environment.project.name} {environment.kind} ({environment.branch})",
            "domains": self._domains(environment),
            "ports_exposes": str(runtime.app_port or 8000),
            "base_directory": _with_leading_slash(runtime.root_directory or "/"),
            "publish_directory": runtime.output_directory,
            "install_command": runtime.install_command,
            "build_command": runtime.build_command,
            # Coolify 422s "The start command field format is invalid" for
            # any plain-text value containing "$" -- specifically that
            # character, confirmed by bisecting (":" and spaces are fine).
            # base64 passes that validation but is never actually decoded
            # before being written verbatim into the built image's CMD
            # (confirmed by inspecting a real generated Dockerfile), so
            # base64 just trades one failure for a silent, worse one
            # (a container that crash-loops on the literal base64 text as
            # its command). The only real fix is to never send "$" at all:
            # substitute the one shell variable our own runtime defaults
            # ever put in a start_command ($PORT) with its literal,
            # already-known value. Only surfaced by a real Django/Flask
            # deploy -- Node's default "npm start" has no "$", and Odoo's
            # start command lives in its Dockerfile's CMD, not this field.
            "start_command": runtime.start_command.replace("$PORT", str(runtime.app_port or 8000)).replace("${PORT}", str(runtime.app_port or 8000)),
            "health_check_enabled": True,
            "health_check_path": runtime.health_check_path or "/",
            "health_check_port": str(runtime.app_port or 8000),
            "health_check_method": "GET",
            "health_check_return_code": 200,
            "is_auto_deploy_enabled": False,
            "is_force_https_enabled": True,
            "private_key_uuid": self.deploy_private_key_uuid,
            # Coolify's /applications/public validates this as base64 --
            # a raw "key=value\n..." string 422s with "The custom_labels
            # should be base64 encoded." (only surfaced by hitting a real
            # Coolify instance, not by any mock).
            "custom_labels": base64.b64encode(
                "\n".join(
                    [
                        f"runcify.project_id={environment.project_id}",
                        f"runcify.environment_id={environment.id}",
                        f"runcify.environment_kind={environment.kind}",
                    ]
                ).encode()
            ).decode(),
        }

        if payload["build_pack"] == "static":
            payload.update({"is_static": True, "is_spa": True, "static_image": "nginx:alpine"})
        if payload["build_pack"] == "dockerfile":
            # Coolify 422s "The base directory/dockerfile location field
            # format is invalid" without a leading slash -- only surfaced
            # by a real Dockerfile-stack deploy (the Node test never hit
            # this branch, it built via nixpacks).
            #
            # base_directory must come from runtime.root_directory (the
            # subfolder this app actually lives in, e.g. a monorepo
            # project's "backend/"), matching every other build_pack --
            # NOT from runtime.build_context, which is a Docker-specific
            # concept (the build context path *relative to* base_directory,
            # almost always "." because Coolify already resolves it there)
            # and has nothing to do with where the app's own Dockerfile
            # lives in the repo. Using build_context here silently dropped
            # root_directory for every real (non-Odoo) dockerfile-stack
            # project whose Dockerfile isn't at the repo root -- only
            # surfaced by a real plain-Dockerfile-stack deploy into a
            # subfolder; Odoo's own dockerfile-pack usage never hit this
            # because ensure_dockerfile() always writes to the repo root,
            # where root_directory defaults to "" ("/") same as
            # build_context did.
            payload["dockerfile_location"] = _with_leading_slash(runtime.dockerfile_path or "Dockerfile")
            payload["base_directory"] = _with_leading_slash(runtime.root_directory or "/")

        memory = _memory_limit(environment)
        cpu = _cpu_limit(environment)
        if memory:
            payload["limits_memory"] = memory
            payload["limits_memory_reservation"] = memory
        if cpu:
            payload["limits_cpus"] = cpu

        return {key: value for key, value in payload.items() if value not in ("", None)}

    def _database_base_payload(self, environment, name: str) -> dict:
        project_uuid = self._ensure_project(environment.project)
        payload = {
            "project_uuid": project_uuid,
            "server_uuid": self._server_uuid(environment),
            "environment_uuid": self._ensure_environment(project_uuid, environment.kind),
            "name": name,
            "description": f"Runcify managed database for {environment.project.name} {environment.kind} ({environment.branch})",
            "is_public": False,
            "instant_deploy": True,
            "limits_memory": "512m",
            "limits_memory_reservation": "512m",
            "tags": ["runcify", f"project:{environment.project_id}", f"environment:{environment.id}"],
        }
        return payload

    def _ensure_database(self, environment) -> None:
        database = environment.project.database
        if database in ("none", "external", "minio") or environment.db_ref:
            return

        name = _clean_slug(f"{environment.project.name}-{environment.kind}-{environment.branch}-db")
        db_name = _clean_slug(f"{environment.project.name}_{environment.kind}_{environment.branch}").replace("-", "_")[:48]
        password = secrets.token_urlsafe(24)

        endpoint = None
        payload = self._database_base_payload(environment, name)
        if database == "postgres":
            endpoint = "/databases/postgresql"
            payload.update(
                {
                    "postgres_user": "app",
                    "postgres_password": password,
                    "postgres_db": db_name,
                    "image": "postgres:16-alpine",
                }
            )
        elif database in ("mysql", "mariadb"):
            endpoint = f"/databases/{database}"
            payload.update(
                {
                    "mysql_user": "app",
                    "mysql_password": password,
                    "mysql_root_password": secrets.token_urlsafe(24),
                    "mysql_database": db_name,
                    "image": "mariadb:11" if database == "mariadb" else "mysql:8",
                }
            )
        elif database == "mongodb":
            endpoint = "/databases/mongodb"
            payload.update(
                {
                    "mongo_initdb_root_username": "app",
                    "mongo_initdb_root_password": password,
                    "image": "mongo:7",
                }
            )
        elif database == "valkey":
            endpoint = "/databases/redis"
            payload.update({"image": "valkey/valkey:8-alpine"})

        if not endpoint:
            return

        created = self._request("POST", endpoint, json={key: value for key, value in payload.items() if value not in ("", None)})
        db_uuid = created.get("uuid") if isinstance(created, dict) else ""
        db_url = ""
        if isinstance(created, dict):
            db_url = (
                created.get("internal_db_url")
                or created.get("internal_database_url")
                or created.get("database_url")
                or created.get("url")
                or ""
            )
        if not db_uuid:
            raise CoolifyAPIError("Coolify database create response did not include uuid.")
        environment.db_ref = db_uuid
        environment.db_url = db_url
        environment.save(update_fields=["db_ref", "db_url"])

    def _ensure_application(self, environment, commit_sha: str) -> str:
        payload = self._application_payload(environment, commit_sha)
        if environment.container_ref:
            # Coolify's PATCH /applications/{uuid} rejects project_uuid/
            # server_uuid/environment_uuid/private_key_uuid with "This
            # field is not allowed." -- they're creation-only, only found
            # by hitting a real instance since no mock validated the
            # payload shape.
            update_payload = {
                key: value
                for key, value in payload.items()
                if key not in ("project_uuid", "server_uuid", "environment_uuid", "private_key_uuid")
            }
            self._request("PATCH", f"/applications/{environment.container_ref}", json=update_payload)
            return environment.container_ref

        # /applications/public silently ignores private_key_uuid (no
        # validation error, just never attaches it) -- a private repo's
        # SSH clone then fails "Permission denied (publickey)." on the
        # real build. /applications/private-deploy-key is the endpoint
        # that actually honors it. Only found by watching a real clone
        # fail; no mock exercises Coolify's endpoint-specific validation.
        create_endpoint = "/applications/private-deploy-key" if self.deploy_private_key_uuid else "/applications/public"
        created = self._request("POST", create_endpoint, json=payload)
        app_uuid = created.get("uuid")
        if not app_uuid:
            raise CoolifyAPIError("Coolify application create response did not include uuid.")
        environment.container_ref = app_uuid
        environment.save(update_fields=["container_ref"])
        return app_uuid

    def _upsert_env(self, app_uuid: str, key: str, value: str):
        # is_buildtime defaults True on Coolify's side, which bakes every
        # value (secrets included) into the image as a Docker build ARG --
        # visible forever after via `docker history` on anyone who gets
        # the image, and exactly what triggered BuildKit's own
        # "SecretsUsedInArgOrEnv" warning on a real Odoo deploy. None of
        # what Runcify injects (DB credentials, RUNCIFY_* identifiers) is
        # actually needed *during* a build -- only once the container
        # starts -- so this is runtime-only for every key, not just
        # secrets, with no loss of function.
        body = {"key": key, "value": value, "is_literal": True, "is_multiline": "\n" in value, "is_buildtime": False, "is_runtime": True}
        try:
            self._request("PATCH", f"/applications/{app_uuid}/envs", json=body)
        except CoolifyAPIError as exc:
            if exc.status_code != 404:
                raise
            self._request("POST", f"/applications/{app_uuid}/envs", json=body)

    def _builtin_env(self, environment) -> dict[str, str]:
        database = environment.project.database
        values = {
            "RUNCIFY_PROJECT_ID": str(environment.project_id),
            "RUNCIFY_ENVIRONMENT_ID": str(environment.id),
            "RUNCIFY_ENVIRONMENT_KIND": environment.kind,
            "RUNCIFY_BRANCH": environment.branch,
        }
        if environment.project.stack != "odoo":
            values["PORT"] = str(self._runtime(environment).app_port or 8000)
        # docs/dev/06-odoo-pipeline.md: the real Odoo base image (not yet
        # built) is meant to have its own entrypoint that maps Runcify's
        # generic DATABASE_URL into whatever Postgres env vars the image
        # expects. The stock public odoo image used here for real-deploy
        # testing instead reads HOST/PORT/USER/PASSWORD directly for its
        # OWN Postgres connection -- and PORT there means the Postgres
        # port, not the app's HTTP port, colliding with the generic PORT
        # above. Setting it here (once, for odoo specifically) rather than
        # injecting nothing means a stock odoo image is at least
        # connectable without a custom entrypoint, even though it still
        # doesn't get the full backup/addons pipeline docs/dev/06 describes.
        if environment.project.stack == "odoo" and database == "postgres" and environment.db_url:
            parsed = urlparse(environment.db_url)
            # environments/odoo_entrypoint.sh also needs the database name
            # itself, not just how to connect -- only surfaced by a real
            # auto-Dockerfile deploy actually reaching the entrypoint
            # ("DB_NAME: DB_NAME is required"); every earlier Odoo test
            # used a hand-written Dockerfile with the name hardcoded in
            # its CMD instead of reading this env var.
            values.update(
                HOST=parsed.hostname or "",
                PORT=str(parsed.port or 5432),
                USER=parsed.username or "",
                PASSWORD=parsed.password or "",
                DB_NAME=parsed.path.lstrip("/"),
                ODOO_ADDONS_PATHS=",".join(getattr(self._runtime(environment), "odoo_addons_paths", None) or []),
            )
        if database in ("none", "external", "minio"):
            return values
        if environment.db_url:
            if database == "mongodb":
                values["MONGO_URL"] = environment.db_url
            elif database == "valkey":
                values["REDIS_URL"] = environment.db_url
            else:
                values["DATABASE_URL"] = environment.db_url
        values["DATABASE_ENGINE"] = database
        if environment.db_ref:
            values["DATABASE_RESOURCE_UUID"] = environment.db_ref
        return values

    def deploy(self, environment, commit_sha: str) -> DeploymentHandle:
        self._ensure_database(environment)
        app_uuid = self._ensure_application(environment, commit_sha)
        self.set_secrets(environment, self._builtin_env(environment))
        # Coolify 4.3.18 moved this from GET to POST ("This endpoint has
        # changed to a POST request.") -- only found by hitting a real
        # instance, no mock caught it.
        result = self._request("POST", "/deploy", params={"uuid": app_uuid, "force": "true"})
        deployment_uuid = ""
        deployments = result.get("deployments") if isinstance(result, dict) else None
        if deployments:
            deployment_uuid = deployments[0].get("deployment_uuid", "")
        if deployment_uuid:
            self._wait_for_deployment(deployment_uuid)
        return DeploymentHandle(image_ref=deployment_uuid or f"coolify:{app_uuid}:{commit_sha[:7]}", container_ref=app_uuid)

    def _wait_for_deployment(self, deployment_uuid: str, timeout_seconds: int = 900, poll_interval_seconds: int = 5) -> None:
        """
        POST /deploy only queues the build -- it returns long before
        nixpacks/docker build finishes. Without waiting here,
        environments/tasks.py's run_deployment calls inspect() immediately
        after deploy() returns and finds a brand-new application that
        hasn't started running yet, marking a perfectly good deploy
        "failed" before the real build had a chance to finish. Only
        surfaced by a real multi-minute build; FakeEngine's instant deploy
        never exercises this path.
        """
        deadline = time.monotonic() + timeout_seconds
        consecutive_network_errors = 0
        while time.monotonic() < deadline:
            try:
                data = self._request("GET", f"/deployments/{deployment_uuid}")
            except CoolifyAPIError as exc:
                # status_code is None for a connection/timeout failure (see
                # _request) as opposed to a real HTTP error response from
                # Coolify -- a poll request timing out under host load
                # mid-build is not the same as the deployment failing, and
                # must not be treated as one. Only a run of these in a row
                # (not one blip) gives up.
                if exc.status_code is not None:
                    raise
                consecutive_network_errors += 1
                if consecutive_network_errors > 5:
                    raise
                time.sleep(poll_interval_seconds)
                continue
            consecutive_network_errors = 0
            status = str(data.get("status", "")).lower()
            if status == "finished":
                return
            if status in ("failed", "cancelled-by-user"):
                raise CoolifyAPIError(f"Coolify deployment {deployment_uuid} did not succeed (status={status}).")
            time.sleep(poll_interval_seconds)
        # Not a failure -- Coolify never reported a terminal status inside
        # this window, which a large image pull or cold nixpacks cache can
        # legitimately exceed. Let the caller check back later against the
        # same deployment_uuid instead of reporting a possibly-still-good
        # build as failed.
        raise DeploymentStillBuilding(
            f"Coolify deployment {deployment_uuid} did not finish within {timeout_seconds}s.",
            resume_token=deployment_uuid,
        )

    def wait_for_deploy(self, environment, resume_token: str) -> DeploymentHandle:
        """Resume waiting on a build already queued/running in Coolify -- does not trigger a new deploy."""
        self._wait_for_deployment(resume_token)
        return DeploymentHandle(image_ref=resume_token, container_ref=environment.container_ref)

    def stop(self, environment) -> None:
        if environment.container_ref:
            self._request("GET", f"/applications/{environment.container_ref}/stop")

    def resume(self, environment) -> None:
        """Start a stopped application again with the image it already has (no build)."""
        if environment.container_ref:
            self._request("GET", f"/applications/{environment.container_ref}/start")

    def net_bytes(self, environment):
        return None  # Coolify gives no traffic counter, so the idle check never puts an app to sleep by itself

    def inspect(self, environment) -> EnvironmentStatus:
        if not environment.container_ref:
            return EnvironmentStatus(False, False, "", "No Coolify application UUID recorded.")
        app = self._request("GET", f"/applications/{environment.container_ref}")
        status = str(app.get("status", "")).lower()
        running = "running" in status or "healthy" in status
        unhealthy_words = ("failed", "error", "exited", "stopped", "unhealthy")
        healthy = running and not any(word in status for word in unhealthy_words)
        return EnvironmentStatus(
            running=running,
            healthy=healthy,
            container_ref=environment.container_ref,
            detail=status or "Coolify returned no status.",
        )

    def stream_logs(self, environment, since: datetime | None):
        try:
            yield from LokiClient().query_range(environment, since)
            return
        except LokiUnavailable:
            pass
        if not environment.container_ref:
            return
        params = {"lines": 500}
        logs = self._request("GET", f"/applications/{environment.container_ref}/logs", params=params)
        lines = logs.get("logs") if isinstance(logs, dict) else logs
        if isinstance(lines, str):
            lines = lines.splitlines()
        now = datetime.now(timezone.utc)
        for line in lines or []:
            text = line.get("message") if isinstance(line, dict) else str(line)
            timestamp = line.get("timestamp") if isinstance(line, dict) else None
            try:
                ts = datetime.fromisoformat(timestamp.replace("Z", "+00:00")) if timestamp else now
            except (AttributeError, ValueError):
                ts = now
            if since and ts < since:
                continue
            level = "error" if "error" in text.lower() else "warning" if "warn" in text.lower() else "info"
            yield LogLine(timestamp=ts, text=text, level=level)

    def get_metrics(self, environment) -> EnvironmentMetrics:
        return PrometheusClient().metrics(environment)

    def get_metrics_history(self, environment, hours: int) -> list[MetricPoint]:
        return PrometheusClient().history(environment, hours)

    def get_slow_routes(self, environment, hours: int) -> list[SlowRoute]:
        return PrometheusClient().slow_routes(environment, hours)

    # Fixed, dedicated low-privilege identity for every shell session that
    # isn't Runcify's own vetted Odoo image -- see _resolve_shell_user's
    # docstring for why this replaced the old "detect a safe user" logic.
    _UNPRIVILEGED_SHELL_USER = "65534:65534"

    def shell_target(self, environment) -> ShellTarget:
        if not environment.container_ref:
            raise CoolifyConfigurationError("Deploy this environment before opening a shell.")
        container_name = self._resolve_running_container_name(environment)
        return ShellTarget(container_ref=container_name, exec_user=self._resolve_shell_user(environment, container_name))

    def _resolve_shell_user(self, environment, container_name: str) -> str:
        """
        docs/dev/19-restricted-shell.md wants every shell session running as
        a non-root, no-sudo user -- a hard platform guarantee, not a
        best-effort one. This used to trust `docker inspect .Config.User`
        first and fall back to a detected "ubuntu" user, reasoning that
        nixpacks' Ubuntu-based build image ships a non-root uid-1000
        "ubuntu" account. Verified against a real deploy that this was
        actually unsafe: that "ubuntu" account is a member of the "sudo"
        group with a real sudo binary present (confirmed via `id ubuntu`
        showing group 27(sudo) and `which sudo` resolving) -- sudo refusing
        without a password only holds because nothing ever sets one, which
        is not a guarantee worth depending on. Worse, a plain "dockerfile"
        stack project (a customer's own arbitrary Dockerfile with no
        declared USER) fell all the way through to literal root -- verified
        by deploying one for real and inspecting the resulting container.

        The fix: only Runcify's own vetted Odoo base image (docker/odoo-
        base/Dockerfile, which this platform builds and controls, declares
        `USER odoo`, and ships no sudo binary at all) gets to use its
        declared Config.User -- that's the app's own real operating user,
        useful for inspecting its filestore/logs. Every other stack
        (nixpacks-built node/python, whose upstream build image Runcify
        doesn't control or vet, and any customer-supplied "dockerfile"
        stack, whose USER declaration is untrusted input) always execs as
        a fixed unprivileged numeric uid:gid (65534:65534, "nobody:nogroup"
        on every Linux base image tested) instead -- confirmed by testing
        against real nixpacks, plain-Dockerfile, and Odoo containers: no
        group membership at all (so `sudo` refuses outright, not just
        "needs a password"), and no write access to the app's own
        root-owned files (can't modify or delete them), while still
        supporting a normal interactive bash session.
        """
        if environment.project.stack == "odoo":
            completed = subprocess.run(
                ["docker", "inspect", container_name, "--format", "{{.Config.User}}"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            user = completed.stdout.decode("utf-8", errors="replace").strip()
            if user and user != "root":
                return user
        return self._UNPRIVILEGED_SHELL_USER

    def _resolve_running_container_name(self, environment) -> str:
        """
        docs/dev/19-restricted-shell.md's SSH gateway (environments/termd.py)
        runs `docker exec {container_ref}` directly against the local Docker
        daemon -- but the actual running container Coolify creates is named
        "{app_uuid}-{timestamp}" (a new suffix on every redeploy), not the
        bare application uuid stored in environment.container_ref. The
        "custom_labels" sent at application creation don't actually land on
        the container (Coolify appears to use them for its own bookkeeping
        only) so this resolves via Coolify's own "coolify.name" container
        label instead, which reliably equals the application uuid. Only
        surfaced by opening a real Shell tab against a real deploy;
        FakeEngine's fake container names equal environment.container_ref
        exactly, so this path never runs there.
        """
        app_uuid = environment.container_ref
        completed = subprocess.run(
            ["docker", "ps", "--filter", f"label=coolify.name={app_uuid}", "--format", "{{.Names}}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        names = completed.stdout.decode("utf-8", errors="replace").strip().splitlines()
        if not names:
            raise CoolifyConfigurationError(f"No running container found for Coolify application {app_uuid}.")
        return names[0]

    def teardown_shell_target(self, environment) -> None:
        pass

    def set_secrets(self, environment, secrets: dict[str, str]) -> None:
        app_uuid = environment.container_ref
        if not app_uuid:
            return
        for key, value in {**self._builtin_env(environment), **secrets}.items():
            self._upsert_env(app_uuid, key, str(value))

    def delete(self, environment) -> None:
        if environment.container_ref:
            self._request("DELETE", f"/applications/{environment.container_ref}")
        if environment.db_ref:
            self._request("DELETE", f"/databases/{environment.db_ref}")

    def dump_data(self, environment) -> bytes:
        database_dump = dump_database(environment.project.database, environment.db_url)
        if environment.project.stack != "odoo":
            return database_dump
        return self._dump_odoo_data(environment, database_dump)

    def restore_data(self, environment, data: bytes) -> None:
        if environment.project.stack != "odoo":
            restore_database(environment.project.database, environment.db_url, data)
            return
        self._restore_odoo_data(environment, data)

    def _odoo_filestore_path(self, environment) -> str:
        runtime = self._runtime(environment)
        value = getattr(runtime, "odoo_filestore_path", "") or "/var/lib/odoo/filestore"
        return value.rstrip("/") or "/var/lib/odoo/filestore"

    def _dump_odoo_data(self, environment, database_dump: bytes) -> bytes:
        filestore_path = self._odoo_filestore_path(environment)
        parent = posixpath.dirname(filestore_path) or "/"
        name = posixpath.basename(filestore_path)
        command = f"test -d {filestore_path!r} && tar -C {parent!r} -czf - {name!r} | base64 -w0 || true"
        result = self._execute_application_command(environment, command)
        if result.exit_code != 0:
            raise CoolifyAPIError(f"Odoo filestore dump failed: {result.output}")
        filestore_b64 = "".join(result.output.split())
        return json.dumps(
            {
                "version": 1,
                "stack": "odoo",
                "database": environment.project.database,
                "database_dump_b64": base64.b64encode(database_dump).decode("ascii"),
                "filestore_path": filestore_path,
                "filestore_tar_gz_b64": filestore_b64,
            }
        ).encode("utf-8")

    def _restore_odoo_data(self, environment, data: bytes) -> None:
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            restore_database(environment.project.database, environment.db_url, data)
            return
        if payload.get("stack") != "odoo":
            restore_database(environment.project.database, environment.db_url, data)
            return

        restore_database(
            environment.project.database,
            environment.db_url,
            base64.b64decode(payload.get("database_dump_b64") or ""),
        )
        filestore = payload.get("filestore_tar_gz_b64") or ""
        if not filestore:
            return
        filestore_path = payload.get("filestore_path") or self._odoo_filestore_path(environment)
        parent = posixpath.dirname(filestore_path) or "/"
        command = f"mkdir -p {parent!r} && printf %s {filestore!r} | base64 -d | tar -C {parent!r} -xzf -"
        result = self._execute_application_command(environment, command)
        if result.exit_code != 0:
            raise CoolifyAPIError(f"Odoo filestore restore failed: {result.output}")

    # environments/odoo_entrypoint.sh's own long-running `odoo` process gets
    # its connection details as CLI flags (--db_host etc, expanded from
    # $HOST/$PORT/$USER/$PASSWORD/$DB_NAME) at container start -- nothing
    # persists them to /etc/odoo/odoo.conf, so a *separate* `odoo` exec
    # into the same container (module updates, neutralize) needs those
    # same flags again or it falls back to Odoo's default connection
    # (localhost, no password) and fails outright. $-prefixed here so the
    # container's own shell expands them from its real environment at
    # exec time, not this process's.
    _ODOO_CONNECTION_FLAGS = '--db_host="$HOST" --db_port="$PORT" --db_user="$USER" --db_password="$PASSWORD" --database="$DB_NAME"'

    def update_modules(self, environment, modules: list[str]) -> ShellResult:
        if environment.project.stack != "odoo":
            return ShellResult(output="update_modules is only meaningful for the odoo stack", exit_code=1)
        if not modules:
            return ShellResult(output="no modules specified, nothing to update", exit_code=0)
        module_list = ",".join(modules)
        command = f"odoo {self._ODOO_CONNECTION_FLAGS} -u {shlex.quote(module_list)} --stop-after-init"
        return self._execute_application_command(environment, command)

    def neutralize(self, environment) -> ShellResult | None:
        """
        docs/dev/20-staging-refresh.md: called after restore_data() puts a
        real production snapshot into a staging/development environment.

        Odoo gets a real, built-in mechanism for this -- confirmed against
        a real deploy: `odoo neutralize` sets ir_config_parameter's
        "database.is_neutralized" flag (which Odoo's own payment/mail/iap
        modules check before doing anything real) and deactivates
        non-essential ir.cron jobs. Not the fake no-op the API used to
        claim happened -- see environments/views.py's
        EnvironmentRefreshFromProductionView, which previously just logged
        a hardcoded list of strings without neutralizing anything at all.

        Every other stack has no such built-in mechanism -- Runcify has no
        generic way to know which columns of an arbitrary customer schema
        hold real PII/secrets, so by default this scrubs nothing there,
        same as always. What it now does instead: if the project has
        ProjectRuntimeConfig.staging_scrub_sql configured, that customer-
        supplied SQL runs directly against `environment`'s (staging/
        development, never production) database right here -- an explicit
        opt-in for a customer who wants the platform to also redact/null
        out specific columns, on top of (or instead of) their own app
        self-neutralizing via RUNCIFY_ENVIRONMENT_KIND (_builtin_env
        above). Still returns None with nothing configured.
        """
        if environment.project.stack == "odoo":
            command = f'odoo neutralize {self._ODOO_CONNECTION_FLAGS}'
            return self._execute_application_command(environment, command)

        scrub_sql = getattr(self._runtime(environment), "staging_scrub_sql", "") or ""
        if not scrub_sql.strip():
            return None
        run_sql(environment.project.database, environment.db_url, scrub_sql)
        return ShellResult(output="staging_scrub_sql applied", exit_code=0)

    def set_maintenance_mode(self, environment, enabled: bool) -> None:
        environment.maintenance_mode = enabled
        environment.save(update_fields=["maintenance_mode"])

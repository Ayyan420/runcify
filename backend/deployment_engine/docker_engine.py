"""
Native deployment engine: talks to Docker directly (local socket, or a remote
host over SSH), so a Runcify install needs no third-party deploy platform.

What it does, per environment:

* clones the exact commit (the GitHub token travels in the process
  environment, never in argv or on disk), builds an image, and starts it on a
  private per-environment network next to its database container;
* blue/green: the new container must pass its HTTP health check *before* it
  joins the proxy network and takes traffic; the old one is then retired. A
  failed build or health check leaves the running version untouched;
* routes domains through Traefik (labels on the container, shared proxy
  network, automatic TLS);
* applies the plan's CPU/RAM limits, drops privileges, and keeps logs,
  stats, a shell target, backups and Odoo module updates working.

It never shells out through a string: every Docker call is an argv list.
Set DEPLOYMENT_ENGINE=docker to use it.
"""

import base64
import io
import ipaddress
import itertools
import json
import logging
import re
import secrets as pysecrets
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from decouple import config

from deployment_engine.adapter import (
    DeploymentHandle,
    EnvironmentMetrics,
    EnvironmentStatus,
    LogLine,
    MetricPoint,
    ShellResult,
    ShellTarget,
    SlowRoute,
)
from deployment_engine.db_tools import NOTHING_TO_DUMP, DatabaseTools

log = logging.getLogger(__name__)

# A staging or development runs on a copy of real data. The first set always wins over the customer's own values, the second only fills gaps.
SAFE_MODE = {
    "MAIL_SUPPRESS_SEND": "1", "DISABLE_EMAIL": "1", "EMAIL_ENABLED": "false", "EMAIL_BACKEND": "django.core.mail.backends.console.EmailBackend",
    "DISABLE_CRON": "1", "CRON_ENABLED": "false", "IS_STAGING": "true",
}
SAFE_MODE_DEFAULTS = {"APP_ENV": "staging", "ENVIRONMENT": "staging"}
# Names that front-end tools copy into the public JavaScript. They must exist while the image is built. Nothing else is given to a build: it would stay in the image.
PUBLIC_BUILD_PREFIXES = ("NEXT_PUBLIC_", "VITE_", "REACT_APP_", "NUXT_PUBLIC_", "PUBLIC_", "EXPO_PUBLIC_", "GATSBY_", "VUE_APP_")

UNPRIVILEGED_SHELL_USER = "65534:65534"
_SIZE_UNITS = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4}


_SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@+-]{0,199}$")
_REGISTRY_TROUBLE = re.compile(r"failed to resolve source metadata|failed to do request|toomanyrequests|TLS handshake timeout|i/o timeout")
_SAFE_REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")


class DockerEngineError(RuntimeError):
    pass


def _slug(environment) -> str:
    return "rc-" + str(environment.id).replace("-", "")[:12]


def _digits(value: str, default: str) -> str:
    match = re.search(r"\d+(?:\.\d+)?", value or "")
    return match.group(0) if match else default


def _to_bytes(text: str) -> float:
    match = re.match(r"\s*([\d.]+)\s*([A-Za-z]*)", text or "")
    if not match:
        return 0.0
    return float(match.group(1)) * _SIZE_UNITS.get(match.group(2).lower() or "b", 1)


def _memory_mb(environment) -> int:
    if environment.ram_mb_override:
        return environment.ram_mb_override
    subscription = getattr(environment.project, "subscription", None)
    plan = getattr(subscription, "plan", None)
    if not plan:
        return 0
    ram = plan.production_ram_mb if environment.kind == "production" else plan.staging_ram_mb
    if environment.kind == "production" and getattr(subscription, "extra_ram_gb", 0):
        ram += subscription.extra_ram_gb * 1024
    return ram


def _cpus(environment) -> str:
    if environment.cpu_override:
        return f"{Decimal(environment.cpu_override).normalize():f}"
    plan = getattr(getattr(environment.project, "subscription", None), "plan", None)
    if not plan:
        return ""
    cpu = plan.production_cpu if environment.kind == "production" else plan.staging_cpu
    return str(Decimal(cpu).normalize())


def free_subnets(pool: str, used: list[str], limit: int = 20):
    """Small ranges out of `pool` that overlap none of `used`: a few, in case somebody else takes one at the same moment."""
    taken = [ipaddress.ip_network(u, strict=False) for u in used if ":" not in u]
    found = (str(n) for n in ipaddress.ip_network(pool).subnets(new_prefix=28) if not any(n.overlaps(t) for t in taken))
    return itertools.islice(found, limit)


class DockerEngine:
    keeps_old_copy = True  # a move to another server can keep the old copy until the new one works (environments/long_ops.py)

    def __init__(self):
        self.proxy_network = config("DOCKER_PROXY_NETWORK", default="runcify-proxy")
        self.subnet_pool = config("DOCKER_SUBNET_POOL", default="10.231.0.0/16")
        self.cert_resolver = config("TRAEFIK_CERT_RESOLVER", default="letsencrypt")
        # Customer domains live in the customer's own DNS zone, so they need a resolver that proves ownership over HTTP(S), not over our DNS account.
        self.custom_cert_resolver = config("TRAEFIK_CUSTOM_CERT_RESOLVER", default="") or self.cert_resolver
        self.certs_volume = config("TRAEFIK_DYNAMIC_VOLUME", default="runcify-traefik-dynamic")
        self.entrypoint = config("TRAEFIK_ENTRYPOINT", default="websecure")
        self.git_base_url = config("RUNCIFY_GIT_BASE_URL", default="https://github.com").rstrip("/")
        self.health_timeout = config("DEPLOY_HEALTH_TIMEOUT_SECONDS", default=180, cast=int)
        self.build_timeout = config("DEPLOY_BUILD_TIMEOUT_SECONDS", default=1800, cast=int)
        self.probe_image = config("DEPLOY_PROBE_IMAGE", default="curlimages/curl:8.10.1")
        self.images_kept = config("IMAGES_KEPT", default=2, cast=int)
        self.tools_image = config("DEPLOY_TOOLS_IMAGE", default="busybox:1.36")
        self.files_backup_limit_mb = config("BACKUP_FILES_MAX_MB", default=2048, cast=int)
        self.switch_seconds = config("DEPLOY_SWITCH_SECONDS", default=4, cast=int)
        self._static_port = None

    # -- docker plumbing -------------------------------------------------

    def _host_args(self, environment) -> list[str]:
        server = getattr(environment, "server", None)
        if server and server.command_runner == "ssh_docker" and server.ssh_user:
            return ["-H", f"ssh://{server.ssh_user}@{server.hostname_or_ip}:{server.ssh_port}"]
        return []

    def _ssh_env(self, environment) -> dict | None:
        """
        `docker -H ssh://` runs the system `ssh` and has no key option, so for a
        server with an SSH key configured, put a tiny `ssh` wrapper first on PATH
        that adds `-i <key>`. The key stays on disk where it already was.
        """
        import hashlib
        import os

        server = getattr(environment, "server", None)
        if not (server and server.command_runner == "ssh_docker" and server.ssh_key_path):
            return None
        real_ssh = shutil.which("ssh") or "/usr/bin/ssh"
        from django.conf import settings

        folder = Path(settings.BASE_DIR) / ".runtime" / f"ssh-{hashlib.sha256(server.ssh_key_path.encode()).hexdigest()[:12]}"
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / "ssh"
        text = f"#!/bin/sh\nexec {shlex.quote(real_ssh)} -i {shlex.quote(server.ssh_key_path)} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new \"$@\"\n"
        if not script.exists() or script.read_text() != text:
            script.write_text(text)
            script.chmod(0o700)
        return {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"}

    def _docker(self, environment, *args, input=None, timeout=120, check=True, env=None, cwd=None) -> subprocess.CompletedProcess:
        env = env if env is not None else self._ssh_env(environment)
        command = ["docker", *self._host_args(environment), *map(str, args)]
        try:
            done = subprocess.run(
                command, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=timeout, env=env, cwd=cwd,
            )
        except FileNotFoundError as exc:
            raise DockerEngineError("Docker is not installed on the machine running Runcify's worker.") from exc
        except subprocess.TimeoutExpired as exc:
            raise DockerEngineError(f"docker {args[0]} timed out after {timeout}s.") from exc
        if check and done.returncode != 0:
            raise DockerEngineError(f"docker {args[0]} failed: {self._text(done.stderr or done.stdout)[-1500:]}")
        return done

    def _stop(self, environment, name: str, seconds: int) -> None:
        """Stops a container. A very busy server can refuse the first time ("did not receive an exit event"): try again, and never fail in silence."""
        for _ in range(2):
            done = self._docker(environment, "stop", "-t", seconds, name, check=False, timeout=90)
            problem = self._text(done.stderr).strip()
            if done.returncode == 0 or "No such container" in problem:
                return
            log.warning("could not stop %s: %s", name, problem[-300:])

    def _stream(self, environment, *args, timeout: int, env=None, cwd=None) -> tuple[int, str]:
        """Runs a docker command, sending each output line to the live build log. Returns (exit code, tail of output)."""
        import threading

        from environments import buildlog

        env = env if env is not None else self._ssh_env(environment)
        command = ["docker", *self._host_args(environment), *map(str, args)]
        try:
            proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=cwd, text=True, errors="replace")
        except FileNotFoundError as exc:
            raise DockerEngineError("Docker is not installed on the machine running Runcify's worker.") from exc
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        tail: list[str] = []
        try:
            for line in proc.stdout:
                buildlog.append(environment.id, line)
                tail.append(line)
                del tail[:-60]
            proc.wait()
        finally:
            timer.cancel()
        if proc.returncode in (-9, 137) and not tail:
            raise DockerEngineError(f"docker {args[0]} timed out after {timeout}s.")
        return proc.returncode, "".join(tail).strip()

    def _say(self, environment, text: str) -> None:
        from environments import buildlog

        buildlog.append(environment.id, f"==> {text}")

    @staticmethod
    def _text(data: bytes | None) -> str:
        return (data or b"").decode("utf-8", errors="replace").strip()

    def _out(self, environment, *args, **kw) -> str:
        return self._text(self._docker(environment, *args, **kw).stdout)

    def _labels(self, environment, role: str) -> list[str]:
        out = []
        for key, value in {
            "runcify.env": str(environment.id), "runcify.project": str(environment.project_id),
            "runcify.kind": environment.kind, "runcify.role": role,
        }.items():
            out += ["--label", f"{key}={value}"]
        return out

    def _ensure_network(self, environment, name: str) -> None:
        if self._docker(environment, "network", "inspect", name, check=False).returncode == 0:
            return
        done = self._docker(environment, "network", "create", name, check=False)
        if done.returncode == 0 or b"already exists" in done.stderr:
            return
        if b"address pool" not in done.stderr:
            raise DockerEngineError(f"The network {name} could not be created: {self._text(done.stderr)[-300:]}")
        # Docker's own ranges are enough for about 30 networks, and every environment has one. From there on they get a small range of ours.
        ids = self._out(environment, "network", "ls", "-q").split()
        used = self._out(environment, "network", "inspect", "-f", "{{range .IPAM.Config}}{{.Subnet}} {{end}}", *ids).split()
        for subnet in free_subnets(self.subnet_pool, used):
            done = self._docker(environment, "network", "create", "--subnet", subnet, name, check=False)
            if done.returncode == 0 or b"already exists" in done.stderr:
                return
            if b"overlap" not in done.stderr:
                break
        raise DockerEngineError(f"The network {name} could not be created: {self._text(done.stderr)[-300:]}")

    def _containers(self, environment, role: str = "app", running_only: bool = False) -> list[str]:
        args = ["ps", "-a" if not running_only else "", "--filter", f"label=runcify.env={environment.id}",
                "--filter", f"label=runcify.role={role}", "--format", "{{.Names}}"]
        names = self._out(environment, *[a for a in args if a]).splitlines()
        return [n for n in names if n]

    # -- runtime config / env -------------------------------------------

    def _runtime(self, environment):
        runtime = getattr(environment.project, "runtime_config", None)
        if runtime:
            return runtime
        from projects.serializers import runtime_defaults_for_stack

        class Defaults:
            pass

        defaults = Defaults()
        for key, value in runtime_defaults_for_stack(environment.project.stack).items():
            setattr(defaults, key, value)
        return defaults

    def _app_port(self, environment) -> int:
        return int(getattr(self._runtime(environment), "app_port", 0) or 8000)

    def _builtin_env(self, environment) -> dict[str, str]:
        from urllib.parse import urlparse as parse

        database = environment.project.database
        values = {
            "RUNCIFY_PROJECT_ID": str(environment.project_id),
            "RUNCIFY_ENVIRONMENT_ID": str(environment.id),
            "RUNCIFY_ENVIRONMENT_KIND": environment.kind,
            "RUNCIFY_BRANCH": environment.branch,
        }
        if environment.project.stack != "odoo":
            values["PORT"] = str(self._app_port(environment))
        if environment.project.stack == "odoo" and database == "postgres" and environment.db_url:
            p = parse(environment.db_url)
            values.update(HOST=p.hostname or "", PORT=str(p.port or 5432), USER=p.username or "", PASSWORD=p.password or "", DB_NAME=p.path.lstrip("/"))
        if environment.project.stack == "odoo":
            values["ODOO_ADDONS_PATHS"] = ",".join(getattr(self._runtime(environment), "odoo_addons_paths", None) or [])
        if database not in ("none", "external", "minio") and environment.db_url:
            key = {"mongodb": "MONGO_URL", "valkey": "REDIS_URL"}.get(database, "DATABASE_URL")
            values[key] = environment.db_url
            values["DATABASE_ENGINE"] = database
        if environment.db_ref:
            values["DATABASE_RESOURCE_UUID"] = environment.db_ref
        return values

    def _full_env(self, environment) -> dict[str, str]:
        merged = self._builtin_env(environment)
        merged.update({s.key: s.value for s in environment.secrets.all()})  # customer values win
        if environment.kind != "production" and not environment.allow_outgoing_mail and environment.project.stack != "odoo":  # Odoo switches itself off, in its database
            merged = {**SAFE_MODE_DEFAULTS, **merged, **SAFE_MODE}
        return merged

    def _build_variables(self, environment) -> dict[str, str]:
        return {s.key: s.value for s in environment.secrets.all() if s.key.startswith(PUBLIC_BUILD_PREFIXES) and "\n" not in s.value}

    # -- database --------------------------------------------------------

    _DB = {
        "postgres": ("postgres:16-alpine", 5432), "mysql": ("mysql:8", 3306), "mariadb": ("mariadb:11", 3306),
        "mongodb": ("mongo:7", 27017), "valkey": ("valkey/valkey:8-alpine", 6379),
    }

    def _ensure_database(self, environment) -> None:
        engine = environment.project.database
        if engine in ("none", "external", "minio") or environment.db_ref or engine not in self._DB:
            return
        slug = _slug(environment)
        image, port = self._DB[engine]
        name, net = f"{slug}-db", f"{slug}-net"
        password = pysecrets.token_urlsafe(24)
        dbname = slug.replace("-", "_")
        self._ensure_network(environment, net)
        envs: dict[str, str] = {}
        if engine == "postgres":
            envs = {"POSTGRES_USER": "app", "POSTGRES_PASSWORD": password, "POSTGRES_DB": dbname}
            url = f"postgresql://app:{password}@{name}:{port}/{dbname}"
            data_dir = "/var/lib/postgresql/data"
        elif engine in ("mysql", "mariadb"):
            envs = {"MYSQL_USER": "app", "MYSQL_PASSWORD": password, "MYSQL_ROOT_PASSWORD": pysecrets.token_urlsafe(24), "MYSQL_DATABASE": dbname}
            url = f"mysql://app:{password}@{name}:{port}/{dbname}"
            data_dir = "/var/lib/mysql"
        elif engine == "mongodb":
            envs = {"MONGO_INITDB_ROOT_USERNAME": "app", "MONGO_INITDB_ROOT_PASSWORD": password}
            url = f"mongodb://app:{password}@{name}:{port}/?authSource=admin"
            data_dir = "/data/db"
        else:
            url = f"redis://{name}:{port}/0"
            data_dir = "/data"
        # The password travels in the environment of this one docker client call, not on a command line.
        run_env = dict(self._ssh_env(environment) or _base_env())  # keeps the SSH key of a remote server
        args = ["run", "-d", "--name", name, "--network", net, "--restart", "unless-stopped", "-v", f"{name}-data:{data_dir}",
                "--security-opt", "no-new-privileges", *self._labels(environment, "db")]
        for key in envs:
            args += ["-e", key]  # `-e KEY` with no value: docker reads it from this process's environment
        run_env.update(envs)
        self._docker(environment, *args, image, env=run_env)
        environment.db_ref = name
        environment.db_url = url
        environment.save(update_fields=["db_ref", "db_url"])
        self._wait_db(environment, name, engine)

    def _wait_db(self, environment, name: str, engine: str) -> None:
        probe = {"postgres": ["pg_isready", "-U", "app"], "mysql": ["mysqladmin", "ping", "-h", "127.0.0.1"], "mariadb": ["healthcheck.sh", "--connect"],
                 "mongodb": ["mongosh", "--quiet", "--eval", "db.runCommand({ping:1})"], "valkey": ["valkey-cli", "ping"]}[engine]
        deadline = time.time() + 90
        while time.time() < deadline:
            if self._docker(environment, "exec", name, *probe, check=False).returncode == 0:
                return
            time.sleep(2)
        raise DockerEngineError(f"The {engine} database did not become ready in 90 seconds.")

    # -- build -----------------------------------------------------------

    def _clone(self, environment, commit_sha: str, dest: Path) -> None:
        gh = getattr(environment.project, "github_installation", None)
        if not gh or gh.installation_id.startswith("manual-"):
            raise DockerEngineError("Connect a real GitHub repository before deploying.")
        env = _base_env()
        env["GIT_TERMINAL_PROMPT"] = "0"
        if self.git_base_url.startswith("https://"):
            from github_integration.client import installation_access_token

            token = installation_access_token(gh.installation_id)
            raw = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraheader", GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {raw}")
        # An all-zero commit is the platform's "not known yet" placeholder: build the branch's newest commit.
        ref = commit_sha if (commit_sha or "").strip("0") else environment.branch
        # A value starting with "-" would be read by git as an option, and a customer chooses branch names.
        if not _SAFE_REF.match(ref or "") or ref.startswith("-") or ".." in ref:
            raise DockerEngineError(f"Refusing to check out the unsafe branch or commit name {ref!r}.")
        if not _SAFE_REPO.match(gh.repo_full_name or ""):
            raise DockerEngineError("The repository name is not valid (expected owner/name).")
        url = f"{self.git_base_url}/{gh.repo_full_name}"
        for args in (["git", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "clone", "--quiet", "--no-checkout", url, str(dest)], ["git", "-C", str(dest), "-c", "core.autocrlf=false", "checkout", "--quiet", ref]):
            done = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=600)
            if done.returncode != 0:
                raise DockerEngineError(f"git {'clone' if 'clone' in args else 'checkout'} failed: {self._text(done.stderr)[-800:]}")

    @staticmethod
    def _missing_npm_script(context: Path, command: str) -> bool:
        """`npm run build` is the default, but a plain server has nothing to build. Only a script that does not exist is skipped, never one that fails."""
        match = re.fullmatch(r"(?:npm|yarn|pnpm) run ([\w:.-]+)", command.strip())
        try:
            scripts = json.loads((context / "package.json").read_text()).get("scripts") or {}
        except (OSError, ValueError, AttributeError):
            return False
        return bool(match) and match.group(1) not in scripts

    def _source_base(self, environment, work: Path) -> str:
        """The operator's own product (branding.SourceStack) as an image, built once per version and commit and shared by every project on this server."""
        src, version = environment.project.source_stack, environment.project.stack_version
        branch = (src.versions or {}).get(version)
        if not branch or not _SAFE_REF.match(branch) or ".." in branch or not _SAFE_REPO.match(src.repo_full_name):
            raise DockerEngineError(f"{src.label} has no usable version {version!r}. Ask the operator to check it (Admin, Own-source stacks).")
        env = _base_env()
        env["GIT_TERMINAL_PROMPT"] = "0"
        if src.token and self.git_base_url.startswith("https://"):
            raw = base64.b64encode(f"x-access-token:{src.token}".encode()).decode()
            env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraheader", GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {raw}")
        dest = work / "source"
        self._say(environment, f"Fetching {src.label} {version}")
        done = subprocess.run(["git", "-c", "core.autocrlf=false", "clone", "--quiet", "--depth", "1", "--branch", branch, f"{self.git_base_url}/{src.repo_full_name}", str(dest)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=900)
        if done.returncode != 0:  # the reason can name the private repository, so it goes to the operator's log only
            log.error("own-source stack %s: git clone failed: %s", src.key, self._text(done.stderr)[-500:].replace(src.token or "\0", "***"))
            raise DockerEngineError(f"{src.label} could not be fetched. The operator has to check the repository, the branch and the token (Admin, Own-source stacks).")
        sha = subprocess.run(["git", "-C", str(dest), "rev-parse", "HEAD"], stdout=subprocess.PIPE, env=env, timeout=30).stdout.decode().strip()[:12]
        image = f"runcify/source-{src.key}:{_digits(version, version)}-{sha}"
        if self._out(environment, "image", "inspect", "-f", "{{.Id}}", image, check=False):
            return image
        dockerfile = (dest / src.dockerfile_path).resolve()
        if dest.resolve() not in dockerfile.parents or not dockerfile.is_file():
            raise DockerEngineError(f"{src.label} has no Dockerfile. The operator has to set its path (Admin, Own-source stacks).")
        shutil.rmtree(dest / ".git", ignore_errors=True)
        self._say(environment, f"Building {src.label} {version} (only the first time)")
        code, tail = self._stream(environment, "build", "--progress=plain", "-t", image, "-f", dockerfile, "--label", "runcify.source=" + src.key, dest, timeout=self.build_timeout)
        if code != 0:
            raise DockerEngineError(f"Building {src.label} failed:\n" + tail[-3000:])
        return image

    def _generate_dockerfile(self, environment, context: Path, work: Path | None = None) -> str | None:
        """Dockerfile text for node/python, or None when the repo's own Dockerfile should be used."""
        stack, rt = environment.project.stack, self._runtime(environment)
        port = self._app_port(environment)
        if environment.project.source_stack_id:
            src = environment.project.source_stack
            base = self._source_base(environment, work)
            user = self._out(environment, "image", "inspect", "-f", "{{.Config.User}}", base, check=False) or "root"
            return f"FROM {base}\nCOPY --chown={user} . {src.addons_path}\n"
        public = "".join(f"ARG {name}\n" for name in self._build_variables(environment))  # the values come as --build-arg
        if stack in ("dockerfile", "odoo"):
            return None
        start = (rt.start_command or "").replace("\n", " ")
        if stack == "node":
            version = _digits(environment.project.stack_version, "22").split(".")[0]
            install = rt.install_command or ("npm ci" if (context / "package-lock.json").exists() else "npm install")
            lines = [f"FROM node:{version}-slim AS build", "WORKDIR /app", *public.splitlines(), "COPY . .", f"RUN {install}"]
            if rt.build_command and not self._missing_npm_script(context, rt.build_command):
                lines.append(f"RUN {rt.build_command}")
            if rt.output_directory and not rt.start_command:
                lines += ["FROM nginx:alpine", f"COPY --from=build /app/{rt.output_directory.strip('/')} /usr/share/nginx/html"]
                self._static_port = 80
                return "\n".join(lines) + "\n"
            lines += [f"ENV NODE_ENV=production PORT={port}", "RUN mkdir -p /data && chown -R node:node /app /data", "USER node", f"EXPOSE {port}", f"CMD [\"sh\", \"-c\", {json.dumps(start or 'npm start')}]"]
            return "\n".join(lines) + "\n"
        version = _digits(environment.project.stack_version, "3.12")
        if (context / "requirements.txt").exists():
            install = "pip install --no-cache-dir -r requirements.txt"
        elif (context / "pyproject.toml").exists():
            install = "pip install --no-cache-dir ."
        else:
            install = "true"
        lines = [f"FROM python:{version}-slim", "ENV PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1", "WORKDIR /app", *public.splitlines(), "COPY . .", f"RUN {install}"]
        if rt.build_command:
            lines.append(f"RUN {rt.build_command}")
        lines += [f"ENV PORT={port}", "RUN useradd --system --uid 10001 app && mkdir -p /data && chown -R app /app /data", "USER app", f"EXPOSE {port}", f"CMD [\"sh\", \"-c\", {json.dumps(start)}]"]
        return "\n".join(lines) + "\n"

    def _fetch_enterprise(self, environment, dest: Path) -> None:
        """Shallow-clones the Odoo Enterprise addons (a private repository) into dest. The token travels in one HTTP header of this git call only."""
        from infrastructure import enterprise

        src = enterprise.source_for(environment.project)
        if not src:
            raise DockerEngineError("This project uses Odoo Enterprise but no Enterprise source is set up. Ask the operator (Admin, Odoo Enterprise source) or add your own repository in the project settings.")
        if not _SAFE_REPO.match(src["repo"]) or not enterprise.SAFE_BRANCH.match(src["branch"]) or src["branch"].startswith("-") or ".." in src["branch"]:
            raise DockerEngineError("The Odoo Enterprise repository or branch name is not valid.")
        env = _base_env()
        env["GIT_TERMINAL_PROMPT"] = "0"
        if self.git_base_url.startswith("https://"):
            raw = base64.b64encode(f"x-access-token:{src['token']}".encode()).decode()
            env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraheader", GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {raw}")
        self._say(environment, f"Fetching the Odoo Enterprise addons (branch {src['branch']})")
        done = subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", src["branch"], f"{self.git_base_url}/{src['repo']}", str(dest)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=900)
        if done.returncode != 0:
            raise DockerEngineError("Could not fetch the Odoo Enterprise addons. Check the token, the repository and that the branch exists. " + self._text(done.stderr).replace(src["token"], "***")[-300:])
        if not (dest / "web_enterprise" / "__manifest__.py").is_file():
            raise DockerEngineError(f"Branch {src['branch']} has no web_enterprise module at its root. The Enterprise modules must sit directly at the root of the branch.")
        shutil.rmtree(dest / ".git", ignore_errors=True)

    def _add_enterprise_layer(self, environment, image: str, work: Path) -> str:
        """A second, tiny image layer on top of the app image that adds the Enterprise addons. The token is not in it (the clone is a build context only)."""
        addons = work / "enterprise"
        self._fetch_enterprise(environment, addons)
        empty = work / "ee-context"
        empty.mkdir()
        dockerfile = work / "Dockerfile.enterprise"
        dockerfile.write_text(
            f"FROM {image}\nUSER root\nCOPY --from=enterprise --chown=odoo:odoo . /mnt/enterprise-addons\nENV ODOO_ENTERPRISE_PATH=/mnt/enterprise-addons\n"
            "RUN if [ -f /etc/odoo/odoo.conf ]; then if grep -q '^addons_path' /etc/odoo/odoo.conf; then sed -i 's#^addons_path *= *#addons_path = /mnt/enterprise-addons,#' /etc/odoo/odoo.conf; "
            "else echo 'addons_path = /mnt/enterprise-addons,/usr/lib/python3/dist-packages/odoo/addons,/mnt/extra-addons' >> /etc/odoo/odoo.conf; fi; fi\nUSER odoo\n")
        final = f"{image}-ee"
        code, tail = self._stream(environment, "build", "--progress=plain", "--build-context", f"enterprise={addons}", "-t", final, "-f", dockerfile, *self._labels(environment, "image"), empty, timeout=self.build_timeout)
        if code != 0:
            raise DockerEngineError("Adding the Odoo Enterprise addons failed:\n" + tail[-2000:])
        return final

    def _build(self, environment, commit_sha: str) -> tuple[str, Path]:
        work = Path(tempfile.mkdtemp(prefix="runcify-build-"))
        try:
            repo = work / "src"
            self._say(environment, f"Cloning {commit_sha[:12] if (commit_sha or '').strip('0') else environment.branch}")
            self._clone(environment, commit_sha, repo)
            rt = self._runtime(environment)
            context = (repo / (rt.root_directory or "").strip("/")).resolve()
            if repo.resolve() not in [context, *context.parents]:
                raise DockerEngineError("The root directory must be inside the repository.")
            self._static_port = None
            text = self._generate_dockerfile(environment, context, work)
            if text is None:
                dockerfile = (context / (rt.dockerfile_path or "Dockerfile")).resolve()
                if context not in dockerfile.parents and dockerfile != context:
                    raise DockerEngineError("The Dockerfile path must be inside the repository.")
                if not dockerfile.is_file():
                    raise DockerEngineError(f"No Dockerfile found at {rt.dockerfile_path or 'Dockerfile'}.")
            else:
                dockerfile = work / "Dockerfile.runcify"
                dockerfile.write_text(text)
            sha = commit_sha[:7] if (commit_sha or "").strip("0") else "head"
            image = f"runcify/{_slug(environment)}:{sha}-{int(time.time())}"
            self._say(environment, f"Building image {image.split('/')[-1]}")
            pull = [] if environment.project.pin_base_image or environment.project.source_stack_id else ["--pull"]  # follow the newest patched base image, unless the project pinned the one it has
            arguments = [part for name, value in self._build_variables(environment).items() for part in ("--build-arg", f"{name}={value}")]
            # The port goes on the image, so that going back to it later needs no build to find out.
            build = ["-t", image, "-f", dockerfile, *arguments, *self._labels(environment, "image"), "--label", f"runcify.port={self._static_port or self._app_port(environment)}", context]
            code, tail = self._stream(environment, "build", "--progress=plain", *pull, *build, timeout=self.build_timeout)
            if code != 0 and pull and _REGISTRY_TROUBLE.search(tail):
                # Docker Hub is down, slow or limiting us. That must not stop a deploy when the base image is already on the server.
                self._say(environment, "The image registry did not answer. Building with the base image this server already has")
                code, tail = self._stream(environment, "build", "--progress=plain", *build, timeout=self.build_timeout)
            if code != 0:
                raise DockerEngineError("Build failed:\n" + tail[-3000:])
            if environment.project.stack == "odoo" and environment.project.edition == "enterprise":
                image = self._add_enterprise_layer(environment, image, work)
            return image, context
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # -- deploy ----------------------------------------------------------

    def _traefik_labels(self, environment, port: int, release: str = "0") -> list[str]:
        """While a new version takes over, two containers carry labels. They share one service, so Traefik spreads visitors over both and
        `retry` moves a request on when the old one has just closed. Router names differ per release, because two routers of the same name
        with different domains would make Traefik drop both."""
        slug = _slug(environment)
        pairs = {"traefik.enable": "true", "traefik.docker.network": self.proxy_network,
                 f"traefik.http.services.{slug}.loadbalancer.server.port": str(port),
                 f"traefik.http.middlewares.{slug}-retry.retry.attempts": "4", f"traefik.http.middlewares.{slug}-retry.retry.initialinterval": "100ms"}
        routers = self._routers(environment)
        if not routers:
            return []
        for name, (hosts, resolver) in routers.items():
            router = f"traefik.http.routers.{name}-{release}"
            pairs[f"{router}.middlewares"] = f"{slug}-retry"
            pairs[f"{router}.rule"] = " || ".join(f"Host(`{h}`)" for h in hosts)
            pairs[f"{router}.entrypoints"] = self.entrypoint
            pairs[f"{router}.service"] = slug
            pairs[f"{router}.tls"] = "true"
            if resolver:
                pairs[f"{router}.tls.certresolver"] = resolver
        args: list[str] = []
        for k, v in pairs.items():
            args += ["--label", f"{k}={v}"]
        return args

    def _routers(self, environment) -> dict[str, tuple[list[str], str]]:
        """{router name: (hosts, certificate resolver)}. The free addresses share one router. Each customer domain gets its own, so a
        certificate that cannot be issued for one name never blocks another. A customer domain counts only once its DNS points here."""
        slug, out = _slug(environment), {}
        domains = list(environment.domains.all())
        own = [d.hostname for d in domains if d.kind != "custom"]
        if own:
            out[slug] = (own, self.cert_resolver)
        for d in domains:
            if d.kind == "custom" and (d.dns_ok or d.ssl_source == "custom"):
                out[f"{slug}-{str(d.id).replace('-', '')[:8]}"] = ([d.hostname], "" if d.ssl_source == "custom" else self.custom_cert_resolver)
        return out

    def sync_certificates(self, environment) -> None:
        """Hands uploaded certificates to Traefik: one file per environment in a volume its file provider watches."""
        slug = _slug(environment)
        entries, files = [], {}
        for d in environment.domains.filter(kind="custom", ssl_source="custom").exclude(custom_certificate_pem=""):
            name = f"{slug}-{str(d.id).replace('-', '')[:8]}"
            files[f"{name}.crt"], files[f"{name}.key"] = d.custom_certificate_pem.strip() + "\n", d.custom_private_key_pem.strip() + "\n"
            entries.append(f"    - certFile: /dynamic/{name}.crt\n      keyFile: /dynamic/{name}.key\n")
        if entries:
            files[f"{slug}.yml"] = "tls:\n  certificates:\n" + "".join(entries)
        elif self._docker(environment, "volume", "inspect", self.certs_volume, check=False).returncode != 0:
            return  # nothing uploaded, and never was
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for filename, text in sorted(files.items()):  # .crt and .key sort before .yml, so they exist when Traefik reads the list
                info = tarfile.TarInfo(filename)
                info.size, info.mode = len(text), 0o600
                tar.addfile(info, io.BytesIO(text.encode()))
        self._in_volume(environment, self.certs_volume, "sh", "-c", 'rm -f "/v/$1".yml "/v/$1"-*.crt "/v/$1"-*.key; tar -C /v -xf -', "sh", slug, data=buffer.getvalue())

    def release(self, environment) -> DeploymentHandle:
        """Starts a fresh container from the image that runs now, with the current variables, domains and limits, and switches to it. No build."""
        names = self._containers(environment, "app")
        if not names:
            raise DockerEngineError("Deploy this environment first.")
        image = self._out(environment, "inspect", "-f", "{{.Config.Image}}", names[0])
        return self._release(environment, image, self._container_port(environment, names[0]), migrate=False)

    def _probe(self, environment, container: str, port: int, path: str) -> bool:
        url = f"http://127.0.0.1:{port}{path if path.startswith('/') else '/' + path}"
        done = self._docker(environment, "run", "--rm", "--network", f"container:{container}", self.probe_image,
                            "-s", "-o", "/dev/null", "-m", "5", "-w", "%{http_code}", url, check=False, timeout=30)
        code = self._text(done.stdout)
        return done.returncode == 0 and code.isdigit() and 200 <= int(code) < 400

    def deploy(self, environment, commit_sha: str) -> DeploymentHandle:
        from environments import buildlog

        buildlog.reset(environment.id)
        try:
            handle = self._deploy(environment, commit_sha)
        except Exception as exc:
            buildlog.append(environment.id, f"==> FAILED: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")
            buildlog.finish(environment.id, False)
            raise
        buildlog.append(environment.id, "==> Done. The new version is serving traffic.")
        buildlog.finish(environment.id, True)
        return handle

    def reuse(self, environment, image: str) -> DeploymentHandle | None:
        """Go back to an image built earlier: no build, no migration. None when this server no longer has it."""
        from environments import buildlog

        port = self._out(environment, "image", "inspect", "-f", '{{index .Config.Labels "runcify.port"}}', image, check=False)
        owner = self._out(environment, "image", "inspect", "-f", '{{index .Config.Labels "runcify.env"}}', image, check=False)
        if not port.isdigit() or owner != str(environment.id):
            return None
        buildlog.reset(environment.id)
        self._say(environment, f"This server still has {image.split('/')[-1]}, so nothing has to be built")
        try:
            handle = self._release(environment, image, int(port), migrate=False)
        except Exception as exc:
            buildlog.append(environment.id, f"==> FAILED: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")
            buildlog.finish(environment.id, False)
            raise
        buildlog.append(environment.id, "==> Done. The earlier version is serving traffic.")
        buildlog.finish(environment.id, True)
        return handle

    def _deploy(self, environment, commit_sha: str) -> DeploymentHandle:
        self._ensure_network(environment, self.proxy_network)
        self._ensure_network(environment, f"{_slug(environment)}-net")
        self._say(environment, "Preparing database and network")
        self._ensure_database(environment)

        image, _ = self._build(environment, commit_sha)
        try:
            return self._release(environment, image, self._static_port or self._app_port(environment), migrate=True)
        except Exception:
            self._docker(environment, "image", "rm", image, check=False)
            raise

    def _release(self, environment, image: str, port: int, migrate: bool) -> DeploymentHandle:
        slug = _slug(environment)
        net = f"{slug}-net"
        rt = self._runtime(environment)
        self._ensure_network(environment, self.proxy_network)
        self.sync_certificates(environment)
        self.guard_mail(environment)
        old = self._containers(environment, "app")  # stopped ones too, so none is left behind
        name = f"{slug}-{int(time.time())}"

        env_file = tempfile.NamedTemporaryFile("w", prefix="runcify-env-", delete=False)
        try:
            for key, value in self._full_env(environment).items():
                if "\n" in str(value):
                    continue  # docker env files are one line per variable
                env_file.write(f"{key}={value}\n")
            env_file.close()
            common = ["--network", net, "--init", "--env-file", env_file.name, "--security-opt", "no-new-privileges", "--cap-drop", "NET_RAW", "--pids-limit", "1024",
                      # --init: an app that is process 1 ignores the polite stop signal, and every deploy would wait 15 seconds to kill it.
                      "--log-opt", "max-size=10m", "--log-opt", "max-file=3", "-v", f"{slug}-data:/data"]
            if _memory_mb(environment):
                common += ["--memory", f"{_memory_mb(environment)}m", "--memory-swap", f"{_memory_mb(environment)}m"]
            if _cpus(environment):
                common += ["--cpus", _cpus(environment)]
            volumes = [f"{slug}-data"]
            if environment.project.stack == "odoo":
                volumes.append(f"{slug}-filestore")
                common += ["-v", f"{slug}-filestore:{self._filestore_path(environment)}"]
            self._own_volumes(environment, image, volumes)
            run = ["run", "-d", "--name", name, "--network-alias", "app", "--restart", "no", *common, *self._labels(environment, "app"), "--label", f"runcify.port={port}",
                   *self._traefik_labels(environment, port, name.rsplit("-", 1)[-1])]
            if migrate and getattr(rt, "migration_command", ""):
                self._say(environment, f"Running migration: {rt.migration_command}")
                self._migrate(environment, image, net, env_file.name, rt.migration_command)
            self._docker(environment, *run, image)
            # Created now, while the variables file exists, and started only after the switch.
            helpers = self._create_helpers(environment, image, name, common)
        finally:
            Path(env_file.name).unlink(missing_ok=True)

        self._say(environment, f"Waiting for the new version to answer on port {port}")
        if not self._wait_healthy(environment, name, port, getattr(rt, "health_check_path", "/") or "/"):
            done = self._docker(environment, "logs", "--tail", "60", name, check=False)
            logs = self._text(done.stdout + done.stderr)  # most programs write why they died to stderr
            self._docker(environment, "rm", "-f", name, *helpers, check=False)
            raise DockerEngineError(f"The new version did not pass its health check, so the running version was kept. Container output:\n{logs[-2000:]}")

        self._say(environment, "Healthy. Switching traffic and retiring the old version")
        # Cut over: it only restarts on its own now that it is known to be healthy.
        self._docker(environment, "update", "--restart", "unless-stopped", name)
        if not self._guard_neighbours(environment, name):
            self._say(environment, "Warning: this app could not be kept from opening connections to other apps on this server. It is tried again every few minutes")
        self._docker(environment, "network", "connect", self.proxy_network, name)
        # Traefik read this container when it started, before it had an address on the proxy network, and joining a network is not an event it
        # listens to. Any container starting is: without this, a first deploy answers 504 until something else happens on the server.
        self._docker(environment, "run", "--rm", "--network", "none", self.tools_image, "true", check=False)
        if old:
            time.sleep(self.switch_seconds)  # Traefik needs a moment to see the new container; until then only the old one gets visitors
        for old_name in old:  # SIGTERM first, so requests in progress can finish
            self._stop(environment, old_name, 15)
            self._docker(environment, "rm", old_name, check=False)
        self._switch_helpers(environment, helpers)
        self._prune_images(environment, keep=image)
        return DeploymentHandle(image_ref=image, container_ref=slug)

    # -- outgoing mail of stagings ----------------------------------------

    _GUARD_IMAGE = "runcify/mail-guard:1"
    # Reads the wanted subnets from its arguments and makes the host's firewall match: adds what is missing, then removes what is no longer wanted.
    _GUARD_SCRIPT = r"""
mark=$1; shift
for ipt in iptables-nft iptables-legacy; do $ipt -S DOCKER-USER >/dev/null 2>&1 && break; ipt=; done
[ -n "$ipt" ] || { echo "no DOCKER-USER chain"; exit 3; }
for net in "$@"; do
  $ipt -C DOCKER-USER -s "$net" -p tcp -m multiport --dports 25,465,587,2525 -m comment --comment "$mark" -j REJECT 2>/dev/null ||
  $ipt -I DOCKER-USER -s "$net" -p tcp -m multiport --dports 25,465,587,2525 -m comment --comment "$mark" -j REJECT || exit 4
done
$ipt -S DOCKER-USER | grep -F -- "$mark" | while read -r _ chain rest; do
  subnet=$(echo "$rest" | sed -n 's/.*-s \([^ ]*\).*/\1/p'); keep=
  for net in "$@"; do [ "$net" = "$subnet" ] && keep=1; done
  [ -n "$keep" ] || $ipt -D DOCKER-USER -s "$subnet" -p tcp -m multiport --dports 25,465,587,2525 -m comment --comment "$mark" -j REJECT
done
exit 0
"""

    # -- apps of different customers --------------------------------------

    # Every app is on the proxy's network, so that visitors reach it. This rule, inside the app's own network space, refuses connections the app itself
    # opens to anything there: other customers' apps, and the platform. Answers to visitors, its database and the internet are not touched. The app
    # cannot remove it, because it has no rights over its network.
    _NEIGHBOUR_SCRIPT = r"""
for net in "$@"; do
  for ipt in iptables-nft iptables-legacy; do
    $ipt -C OUTPUT -d "$net" -m conntrack --ctstate NEW -j REJECT 2>/dev/null && continue 2
    $ipt -A OUTPUT -d "$net" -m conntrack --ctstate NEW -j REJECT 2>/dev/null && continue 2
  done
  exit 4
done
"""

    def guard_neighbours(self, environment) -> bool:
        """For the running app. A container that restarts by itself loses the rule, so this also runs every few minutes (environments/maintenance.py)."""
        return all([self._guard_neighbours(environment, name) for name in self._containers(environment, "app", running_only=True)])

    def _guard_neighbours(self, environment, name: str) -> bool:
        """Never stops a deploy."""
        from django.core.cache import cache

        if not getattr(self, "mail_guard", True):
            return True
        try:
            key = "neighbours:" + self._out(environment, "inspect", "-f", "{{.Id}}{{.State.StartedAt}}", name).replace(" ", "")
            if cache.get(key):
                return True
            subnets = [s for s in self._out(environment, "network", "inspect", "-f", "{{range .IPAM.Config}}{{.Subnet}} {{end}}", self.proxy_network).split() if ":" not in s]
            self._ensure_guard_image(environment)
            self._docker(environment, "run", "--rm", "--network", f"container:{name}", "--cap-drop", "ALL", "--cap-add", "NET_ADMIN", "--cap-add", "NET_RAW", self._GUARD_IMAGE,
                         "sh", "-c", self._NEIGHBOUR_SCRIPT, "guard", *subnets, timeout=60)
            cache.set(key, 1, 86400)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("%s could not be kept from its neighbours: %s", name, exc)
            return False

    def _ensure_guard_image(self, environment) -> None:
        if not self._out(environment, "image", "inspect", "-f", "{{.Id}}", self._GUARD_IMAGE, check=False):
            self._docker(environment, "build", "-t", self._GUARD_IMAGE, "-", input=b"FROM alpine:3.20\nRUN apk add --no-cache iptables iptables-legacy\n", timeout=300)

    guard_name = ""  # the live tests set it, so that runs side by side leave each other's rules alone

    def guard_mail(self, environment) -> bool:
        """One at a time per server: of two deploys at the same moment, the slower one would write a list from before the other's staging existed."""
        from django.core.cache import cache

        if not getattr(self, "mail_guard", True):
            return False
        key, mine = f"mail-guard:{environment.server_id or 'local'}{self.guard_name}", pysecrets.token_hex(8)
        for _ in range(240):
            if cache.add(key, mine, 420):
                break
            time.sleep(0.5)
        try:
            return self._guard_mail(environment)
        finally:
            if cache.get(key) == mine:
                cache.delete(key)

    def _guard_mail(self, environment) -> bool:
        """Refuses the mail ports to every staging and development on this environment's server, whatever the app tries. Rules vanish at a reboot, so this also
        runs at every deploy and every quarter of an hour (environments/maintenance.py). Never stops a deploy."""
        from environments.models import Environment

        same_place = Environment.objects.filter(server_id=environment.server_id).exclude(kind="production").exclude(allow_outgoing_mail=True)
        wanted = {f"{_slug(e)}-net" for e in same_place}
        try:
            exists = set(self._out(environment, "network", "ls", "--format", "{{.Name}}").split())
            names = sorted(wanted & exists)
            subnets = self._out(environment, "network", "inspect", "-f", "{{range .IPAM.Config}}{{.Subnet}} {{end}}", *names).split() if names else []
            if not self._out(environment, "image", "inspect", "-f", "{{.Id}}", self._GUARD_IMAGE, check=False):
                if not subnets:
                    return True  # nothing was ever blocked here
                self._ensure_guard_image(environment)
            self._docker(environment, "run", "--rm", "-i", "--network", "host", "--cap-drop", "ALL", "--cap-add", "NET_ADMIN", "--cap-add", "NET_RAW", self._GUARD_IMAGE,
                         "sh", "-c", self._GUARD_SCRIPT, "guard", f"runcify-mail-{self.guard_name or str(environment.server_id or 'local')[:8]}", *[s for s in subnets if ":" not in s], timeout=60)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("mail could not be blocked for the stagings on server %s: %s", environment.server_id, exc)
            if environment.kind != "production" and not environment.allow_outgoing_mail:
                self._say(environment, "Warning: this server's firewall could not be set, so only the safe-mode variables keep this copy from sending mail")
            return False

    def host_load(self, server) -> dict:
        """How busy the whole machine is, in percent: {cpu, ram, disk}. Reads the kernel's own counters, one second apart."""
        script = ("head -1 /proc/stat; sleep 1; head -1 /proc/stat; grep -E '^(MemTotal|MemAvailable):' /proc/meminfo; df -kP /hostdisk | tail -1")
        text = self._out(SimpleNamespace(server=server), "run", "--rm", "--network", "none", "-v", "/etc/hostname:/hostdisk:ro", self.tools_image, "sh", "-c", script, timeout=60)
        rows = [line.split() for line in text.splitlines()]
        first, second = ([int(v) for v in r[1:9]] for r in rows[:2])
        spent = [b - a for a, b in zip(first, second)]
        memory = {r[0].rstrip(":"): int(r[1]) for r in rows[2:4]}
        disk = rows[4]
        return {"cpu": round(100 * (1 - (spent[3] + spent[4]) / max(sum(spent), 1)), 1),  # fields 4 and 5 are idle and waiting for the disk
                "ram": round(100 * (1 - memory["MemAvailable"] / memory["MemTotal"]), 1),
                "disk": float(disk[4].rstrip("%"))}

    def _own_volumes(self, environment, image: str, volumes: list[str]) -> None:
        """Docker makes a new volume root's. An image that runs as another user (Odoo, most careful Dockerfiles) could not write to it."""
        user = self._out(environment, "image", "inspect", "-f", "{{.Config.User}}", image, check=False)
        if not user or user.split(":")[0] in ("root", "0"):
            return
        mounts = [part for i, name in enumerate(volumes) for part in ("-v", f"{name}:/rc-own/{i}")]
        # With the image itself, because only it knows its user's name. No chown in it (a distroless image)? Then nothing changes.
        self._docker(environment, "run", "--rm", "--network", "none", "-u", "0", "--entrypoint", "chown", *mounts, image,
                     user if ":" in user else f"{user}:", *[f"/rc-own/{i}" for i in range(len(volumes))], check=False)

    _HELPERS = ("worker", "scheduler")

    def _create_helpers(self, environment, image: str, name: str, common: list[str]) -> list[str]:
        """The project's worker and scheduler commands (Celery, a queue, a cron loop): the same image, variables, files and limits as the app, no public address."""
        rt, made = self._runtime(environment), []
        for role in self._HELPERS:
            command = (getattr(rt, f"{role}_command", "") or "").strip()
            if command:
                helper = f"{name}-{role}"
                self._docker(environment, "create", "--name", helper, "--restart", "unless-stopped", *common, *self._labels(environment, role), image, "sh", "-c", command)
                made.append(helper)
        return made

    def _switch_helpers(self, environment, new: list[str]) -> None:
        """Old ones stop before new ones start: two schedulers at once would run every job twice."""
        for role in self._HELPERS:
            for old in self._containers(environment, role):
                if old not in new:
                    self._stop(environment, old, 30)
                    self._docker(environment, "rm", "-f", old, check=False)
        for helper in new:
            self._say(environment, f"Starting the {helper.rsplit('-', 1)[-1]}")
            self._docker(environment, "start", helper)

    def _app_side(self, environment, **kw) -> list[str]:
        """The app and its helpers: everything that writes to the database."""
        return [n for role in ("app", *self._HELPERS) for n in self._containers(environment, role, **kw)]

    def _migrate(self, environment, image: str, net: str, env_file: str, command: str) -> None:
        done = self._docker(environment, "run", "--rm", "--network", net, "--env-file", env_file, image, "sh", "-c", command, check=False, timeout=900)
        if done.returncode != 0:
            raise DockerEngineError("The migration command failed, so nothing was switched:\n" + self._text(done.stderr or done.stdout)[-2000:])

    def _wait_healthy(self, environment, container: str, port: int, path: str) -> bool:
        deadline = time.time() + self.health_timeout
        while time.time() < deadline:
            state = self._out(environment, "inspect", "-f", "{{.State.Running}} {{.State.ExitCode}}", container, check=False)
            if not state.startswith("true"):
                return False
            if self._probe(environment, container, port, path):
                return True
            time.sleep(3)
        return False

    def _prune_images(self, environment, keep: str) -> None:
        images = self._out(environment, "image", "ls", "--filter", f"label=runcify.env={environment.id}", "--format", "{{.Repository}}:{{.Tag}}", check=False).splitlines()
        stale = [i for i in sorted(images, reverse=True) if i != keep][max(self.images_kept - 1, 0):]
        for image in stale:
            self._docker(environment, "image", "rm", image, check=False)

    def wait_for_deploy(self, environment, resume_token: str) -> DeploymentHandle:
        raise DockerEngineError("This engine builds synchronously; there is no build to resume.")

    # -- lifecycle -------------------------------------------------------

    def stop(self, environment) -> None:
        for name in self._app_side(environment) + self._containers(environment, "db"):
            self._stop(environment, name, 15)

    def resume(self, environment) -> None:
        for name in self._containers(environment, "db") + self._app_side(environment):
            self._docker(environment, "start", name, check=False)
        self.guard_neighbours(environment)

    def net_bytes(self, environment):
        """Total bytes in and out of the app container since it started, or None if it is not running."""
        names = self._containers(environment, "app", running_only=True)
        if not names:
            return None
        raw = self._out(environment, "stats", "--no-stream", "--format", "{{.NetIO}}", names[0], check=False, timeout=30)
        if "/" not in raw:
            return None
        return int(sum(_to_bytes(part) for part in raw.split("/")))

    def cleanup(self, server) -> str:
        """Frees disk on one server: dangling images and build cache older than a week. Volumes are never touched."""
        env = SimpleNamespace(server=server)
        images = self._out(env, "image", "prune", "-f", check=False, timeout=300)
        cache = self._out(env, "builder", "prune", "-f", "--filter", "until=168h", check=False, timeout=300)
        return f"{images.splitlines()[-1] if images else ''} | {cache.splitlines()[-1] if cache else ''}"

    def inspect(self, environment) -> EnvironmentStatus:
        names = self._containers(environment, "app")
        if not names:
            return EnvironmentStatus(False, False, "", "No container has been deployed yet.")
        state = json.loads(self._out(environment, "inspect", "-f", "{{json .State}}", names[0]) or "{}")
        running = bool(state.get("Running"))
        return EnvironmentStatus(running=running, healthy=running and not state.get("Restarting"), container_ref=names[0], detail=state.get("Status", ""))

    def stop_app(self, environment) -> None:
        """Stops the app but not its database, so data can be copied while nothing writes to it."""
        for name in self._app_side(environment, running_only=True):
            self._stop(environment, name, 15)

    def delete(self, environment) -> None:
        self.remove(environment)
        if environment.db_ref and environment.db_ref != "none":
            # The database went with its volume. Forget it, or the next deploy (for example on another server) would not create a new one.
            environment.db_ref, environment.db_url = "", ""
            environment.save(update_fields=["db_ref", "db_url"])

    def remove(self, environment) -> None:
        """Removes everything this environment has on environment.server. Changes nothing in the platform's own records."""
        slug = _slug(environment)
        for name in self._app_side(environment) + self._containers(environment, "db"):
            self._docker(environment, "rm", "-f", name, check=False, timeout=60)
        for volume in (f"{slug}-data", f"{slug}-filestore", f"{slug}-db-data"):
            self._docker(environment, "volume", "rm", "-f", volume, check=False)
        self._docker(environment, "network", "rm", f"{slug}-net", check=False)
        images = self._out(environment, "image", "ls", "--filter", f"label=runcify.env={environment.id}", "--format", "{{.Repository}}:{{.Tag}}", check=False).splitlines()
        for image in images:
            self._docker(environment, "image", "rm", image, check=False)

    def set_secrets(self, environment, secrets: dict[str, str]) -> None:
        """Values are read from the encrypted Secret rows at deploy time; they apply on the next deploy."""
        return None

    # -- logs and metrics ------------------------------------------------

    def stream_logs(self, environment, since: datetime | None):
        names = self._containers(environment, "app")
        if not names:
            return
        args = ["logs", "--timestamps", "--tail", "500"]
        if since:
            args += ["--since", since.astimezone(timezone.utc).isoformat()]
        yield from self._read_logs(environment, args, names[0], "")
        for role in self._HELPERS:
            for name in self._containers(environment, role):
                yield from self._read_logs(environment, args, name, f"[{role}] ")

    def _read_logs(self, environment, args: list[str], name: str, prefix: str):
        done = self._docker(environment, *args, name, check=False, timeout=30)
        for raw in (done.stdout + done.stderr).decode("utf-8", errors="replace").splitlines():
            stamp, _, text = raw.partition(" ")
            try:
                ts = datetime.fromisoformat(stamp.replace("Z", "+00:00")[:32])
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
            except ValueError:
                ts, text = datetime.now(timezone.utc), raw
            lower = text.lower()
            yield LogLine(timestamp=ts, text=prefix + text, level="error" if "error" in lower or "traceback" in lower else "warning" if "warn" in lower else "info")

    def _disk_used_gb(self, environment) -> float:
        """What the environment keeps on disk: its database and its files. Measured at most every ten minutes, because counting takes a while."""
        from django.core.cache import cache

        key = f"disk-used:{environment.id}"
        used = cache.get(key)
        if used is None:
            volumes = self._out(environment, "volume", "ls", "-q", "--filter", f"name={_slug(environment)}-", check=False).split()
            mounts = [part for i, name in enumerate(volumes) for part in ("-v", f"{name}:/v/{i}:ro")]
            out = self._out(environment, "run", "--rm", "--network", "none", *mounts, self.tools_image, "du", "-sm", "/v", check=False, timeout=60) if volumes else ""
            used = round(int(out.split()[0]) / 1024, 2) if out[:1].isdigit() else 0.0
            cache.set(key, used, 600)
        return used

    def get_metrics(self, environment) -> EnvironmentMetrics:
        names = self._containers(environment, "app", running_only=True)
        zero = EnvironmentMetrics(0.0, 0, _memory_mb(environment), 0.0, 0, 0.0, 0.0, 0.0, 0, 0, 0)
        if not names:
            return zero
        stats = json.loads(self._out(environment, "stats", "--no-stream", "--format", "{{json .}}", names[0], timeout=30) or "{}")
        used, _, limit = stats.get("MemUsage", "0 / 0").partition("/")
        started = self._out(environment, "inspect", "-f", "{{.State.StartedAt}}", names[0], check=False)
        try:
            uptime = int((datetime.now(timezone.utc) - datetime.fromisoformat(started[:26] + "+00:00")).total_seconds())
        except ValueError:
            uptime = 0
        lines = list(self.stream_logs(environment, datetime.fromtimestamp(time.time() - 86400, timezone.utc)))
        plan = getattr(getattr(environment.project, "subscription", None), "plan", None)
        from environments.accesslog import traffic_now

        traffic = traffic_now(environment)
        return EnvironmentMetrics(
            cpu_percent=float(stats.get("CPUPerc", "0").strip("%") or 0), ram_used_mb=int(_to_bytes(used) / 1024**2),
            ram_limit_mb=int(_to_bytes(limit) / 1024**2) or _memory_mb(environment), disk_used_gb=self._disk_used_gb(environment),
            disk_limit_gb=plan.storage_gb if plan else 0, requests_per_minute=traffic["rpm"], avg_response_ms=traffic["avg_ms"], error_rate_percent=traffic["error_rate"],
            uptime_seconds=max(uptime, 0), log_error_count_24h=sum(1 for l in lines if l.level == "error"),
            log_warning_count_24h=sum(1 for l in lines if l.level == "warning"),
        )

    records_history = True  # environments.monitoring.collect_metric_samples stores a reading every minute

    def get_metrics_history(self, environment, hours: int) -> list[MetricPoint]:
        from environments.monitoring import history

        return history(environment, hours)

    def get_slow_routes(self, environment, hours: int) -> list[SlowRoute]:
        from environments.accesslog import slow_routes

        return [SlowRoute(path=p, avg_ms=round(ms, 1), call_count=n) for p, ms, n in slow_routes(environment, hours)]

    # -- shell -----------------------------------------------------------

    def shell_target(self, environment) -> ShellTarget:
        names = self._containers(environment, "app", running_only=True)
        if not names:
            raise DockerEngineError("Deploy this environment before opening a shell.")
        # The app's own user, so files in /data can be read and written. An image that runs as root gets an unprivileged user instead.
        configured = self._out(environment, "inspect", "-f", "{{.Config.User}}", names[0], check=False)
        user = configured if configured and configured.split(":")[0] not in ("root", "0") else UNPRIVILEGED_SHELL_USER
        return ShellTarget(container_ref=names[0], exec_user=user, docker_args=tuple(self._host_args(environment)), env=self._ssh_env(environment))

    def teardown_shell_target(self, environment) -> None:
        return None

    # -- data ------------------------------------------------------------

    def _exec(self, environment, command: str, timeout: int = 900) -> ShellResult:
        names = self._containers(environment, "app", running_only=True)
        if not names:
            raise DockerEngineError("Deploy this environment before running container commands.")
        done = self._docker(environment, "exec", names[0], "sh", "-c", command, check=False, timeout=timeout)
        return ShellResult(output=self._text(done.stdout + done.stderr), exit_code=done.returncode)

    def _filestore_path(self, environment) -> str:
        value = getattr(self._runtime(environment), "odoo_filestore_path", "") or "/var/lib/odoo/filestore"
        return value.rstrip("/") or "/var/lib/odoo/filestore"

    def _database(self, environment) -> DatabaseTools:
        """The dump, restore and SQL tools of this environment's own database container."""
        container = environment.db_ref
        if environment.project.database not in NOTHING_TO_DUMP and container in ("", None, "none"):
            raise DockerEngineError("This environment has no database yet. Deploy it first.")

        def run(args, data=None):
            user = ["-u", "postgres"] if environment.project.database == "postgres" else []
            return self._docker(environment, "exec", "-i", *user, container, *args, input=data, timeout=3600, check=False)

        return DatabaseTools(environment.project.database, _slug(environment).replace("-", "_"), run)

    def _in_volume(self, environment, volume: str, *command, data=None, read_only=False) -> bytes:
        """Runs one small command with a volume mounted at /v. Works for any app image, even one without a shell or tar."""
        mount = f"{volume}:/v" + (":ro" if read_only else "")
        return self._docker(environment, "run", "--rm", "-i", "--network", "none", "-v", mount, self.tools_image, *command, input=data, timeout=3600).stdout

    def _dump_files(self, environment, volume: str) -> bytes:
        if self._docker(environment, "volume", "inspect", volume, check=False).returncode != 0:
            return b""
        size_mb = int((self._in_volume(environment, volume, "du", "-sm", "/v", read_only=True).split() or [b"0"])[0])
        if size_mb > self.files_backup_limit_mb:
            raise DockerEngineError(f"The app's files are {size_mb} MB, over the {self.files_backup_limit_mb} MB limit for one backup (BACKUP_FILES_MAX_MB).")
        return self._in_volume(environment, volume, "tar", "-C", "/v", "-czf", "-", ".", read_only=True)

    def _restore_files(self, environment, volume: str, archive: bytes) -> None:
        # Unpack next to the live files first, so a damaged archive cannot leave an empty folder behind.
        script = "rm -rf /v/.rc-restore && mkdir /v/.rc-restore && tar -C /v/.rc-restore -xzf - && " \
                 "find /v -mindepth 1 -maxdepth 1 ! -name .rc-restore -exec rm -rf {} + && " \
                 "cp -a /v/.rc-restore/. /v/ && rm -rf /v/.rc-restore"
        self._in_volume(environment, volume, "sh", "-c", script, data=archive)

    def dump_data(self, environment) -> bytes:
        """The database plus the files the app keeps in /data (and Odoo's filestore), as one JSON bundle."""
        slug = _slug(environment)
        asleep = environment.project.database not in NOTHING_TO_DUMP and environment.db_ref not in ("", None, "none") and \
            self._out(environment, "inspect", "-f", "{{.State.Running}}", environment.db_ref, check=False) == "false"
        if asleep:  # a sleeping environment can be backed up without waking the app
            self._docker(environment, "start", environment.db_ref)
            self._wait_db(environment, environment.db_ref, environment.project.database)
        try:
            return self._bundle(environment, slug)
        finally:
            if asleep:
                self._stop(environment, environment.db_ref, 15)

    def _bundle(self, environment, slug: str) -> bytes:
        bundle = {
            "version": 2, "stack": environment.project.stack, "database": environment.project.database,
            "database_dump_b64": base64.b64encode(self._database(environment).dump()).decode("ascii"),
            "files_tar_gz_b64": base64.b64encode(self._dump_files(environment, f"{slug}-data")).decode("ascii"),
        }
        if environment.project.stack == "odoo":
            bundle["filestore_path"] = self._filestore_path(environment)
            bundle["filestore_volume_tar_gz_b64"] = base64.b64encode(self._dump_files(environment, f"{slug}-filestore")).decode("ascii")
        return json.dumps(bundle).encode("utf-8")

    # Runs on restored Odoo data before a staging copy can use it: no scheduled job or mail server of production may fire from there,
    # not even in the seconds until `odoo neutralize` runs.
    _ODOO_QUIET = "UPDATE ir_cron SET active = false; UPDATE ir_mail_server SET active = false; UPDATE fetchmail_server SET active = false;"

    def restore_data(self, environment, data: bytes) -> None:
        """Replaces the environment's data with a backup's, then restarts the app so nothing keeps working on the old data."""
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        bundle = payload if isinstance(payload, dict) and "database_dump_b64" in payload else None
        dump = base64.b64decode(bundle["database_dump_b64"] or "") if bundle else data
        slug = _slug(environment)
        quiet = self._ODOO_QUIET if environment.project.stack == "odoo" and environment.kind != "production" else ""
        if dump and environment.project.database not in NOTHING_TO_DUMP:
            self._database(environment).restore(dump, before_swap=quiet)
        bundle = bundle or {}
        if bundle.get("files_tar_gz_b64"):
            self._restore_files(environment, f"{slug}-data", base64.b64decode(bundle["files_tar_gz_b64"]))
        filestore = bundle.get("filestore_volume_tar_gz_b64") or bundle.get("filestore_tar_gz_b64")
        if filestore:
            self._restore_filestore(environment, base64.b64decode(filestore))
        for role in self._HELPERS:
            for name in self._containers(environment, role, running_only=True):
                self._docker(environment, "restart", "-t", "15", name, timeout=90)
        for name in self._containers(environment, "app", running_only=True):
            self._docker(environment, "restart", "-t", "15", name, timeout=90)
            rt = self._runtime(environment)
            if not self._wait_healthy(environment, name, self._container_port(environment, name), getattr(rt, "health_check_path", "/") or "/"):
                raise DockerEngineError("The data was restored, but the app did not answer again afterwards. Check its logs.")

    def _container_port(self, environment, name: str) -> int:
        value = self._out(environment, "inspect", "-f", '{{index .Config.Labels "runcify.port"}}', name, check=False)
        return int(value) if value.isdigit() else self._app_port(environment)

    def _restore_filestore(self, environment, archive: bytes) -> None:
        """Odoo keeps attachments in filestore/<database name>/ab/abcdef. The backup may come from another environment (another
        database name) or from an uploaded Odoo zip, so find the folder that holds the ab/ folders and put it under THIS database's name."""
        volume, database = f"{_slug(environment)}-filestore", _slug(environment).replace("-", "_")
        script = 'set -e; rm -rf /v/.rc-in; mkdir /v/.rc-in; tar -C /v/.rc-in -xzf -; src=/v/.rc-in; if [ -d "$src/filestore" ]; then src=$src/filestore; fi; ' \
                 'if [ -z "$(find "$src" -mindepth 1 -maxdepth 1 -type d -name "??")" ]; then inner=$(find "$src" -mindepth 1 -maxdepth 1 -type d | head -1); src=${inner:-$src}; fi; ' \
                 'rm -rf "/v/$1"; mkdir "/v/$1"; cp -a "$src/." "/v/$1/"; chown -R "$(stat -c %u:%g /v)" "/v/$1"; rm -rf /v/.rc-in'
        self._in_volume(environment, volume, "sh", "-c", script, "sh", database, data=archive)

    # The same module folders the entrypoint gives the running Odoo. Without them a command would not know the customer's own modules.
    _ODOO_PATHS = ('A=/usr/lib/python3/dist-packages/odoo/addons; [ -z "$ODOO_ENTERPRISE_PATH" ] || A="$ODOO_ENTERPRISE_PATH,$A"; '
                   'for p in $(echo "$ODOO_ADDONS_PATHS" | tr , " ") .; do d="/mnt/extra-addons/$p"; if ls "$d"/*/__manifest__.py >/dev/null 2>&1; then A="$A,$d"; fi; done; ')
    _ODOO_FLAGS = '--db_host="$HOST" --db_port="$PORT" --db_user="$USER" --db_password="$PASSWORD" --database="$DB_NAME" --addons-path="$A"'

    def update_modules(self, environment, modules: list[str]) -> ShellResult:
        if environment.project.stack != "odoo":
            return ShellResult(output="update_modules is only meaningful for the odoo stack", exit_code=1)
        if not modules:
            return ShellResult(output="no modules specified, nothing to update", exit_code=0)
        return self._exec(environment, f"{self._ODOO_PATHS}odoo {self._ODOO_FLAGS} -u {shlex.quote(','.join(modules))} --stop-after-init --no-http")

    def set_maintenance_mode(self, environment, enabled: bool) -> None:
        environment.maintenance_mode = enabled
        environment.save(update_fields=["maintenance_mode"])

    def neutralize(self, environment) -> ShellResult | None:
        if environment.project.stack == "odoo":
            return self._exec(environment, f"{self._ODOO_PATHS}odoo neutralize {self._ODOO_FLAGS}")
        sql = getattr(self._runtime(environment), "staging_scrub_sql", "") or ""
        if not sql.strip():
            return None
        self._database(environment).sql(sql)
        return ShellResult(output="staging_scrub_sql applied", exit_code=0)


def _base_env() -> dict[str, str]:
    import os

    return {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG", "SSH_AUTH_SOCK", "LANG", "TMPDIR")}

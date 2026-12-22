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
import json
import logging
import posixpath
import re
import secrets as pysecrets
import shlex
import shutil
import subprocess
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
from deployment_engine.database_backups import dump_database, restore_database, run_sql

log = logging.getLogger(__name__)

UNPRIVILEGED_SHELL_USER = "65534:65534"
_SIZE_UNITS = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4}


_SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@+-]{0,199}$")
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
    subscription = getattr(environment.project, "subscription", None)
    plan = getattr(subscription, "plan", None)
    if not plan:
        return 0
    ram = plan.production_ram_mb if environment.kind == "production" else plan.staging_ram_mb
    if environment.kind == "production" and getattr(subscription, "extra_ram_gb", 0):
        ram += subscription.extra_ram_gb * 1024
    return ram


def _cpus(environment) -> str:
    plan = getattr(getattr(environment.project, "subscription", None), "plan", None)
    if not plan:
        return ""
    cpu = plan.production_cpu if environment.kind == "production" else plan.staging_cpu
    return str(Decimal(cpu).normalize())


class DockerEngine:
    def __init__(self):
        self.proxy_network = config("DOCKER_PROXY_NETWORK", default="runcify-proxy")
        self.cert_resolver = config("TRAEFIK_CERT_RESOLVER", default="letsencrypt")
        self.entrypoint = config("TRAEFIK_ENTRYPOINT", default="websecure")
        self.git_base_url = config("RUNCIFY_GIT_BASE_URL", default="https://github.com").rstrip("/")
        self.health_timeout = config("DEPLOY_HEALTH_TIMEOUT_SECONDS", default=180, cast=int)
        self.build_timeout = config("DEPLOY_BUILD_TIMEOUT_SECONDS", default=1800, cast=int)
        self.probe_image = config("DEPLOY_PROBE_IMAGE", default="curlimages/curl:8.10.1")
        self.images_kept = config("IMAGES_KEPT", default=2, cast=int)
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
        if self._docker(environment, "network", "inspect", name, check=False).returncode != 0:
            self._docker(environment, "network", "create", name)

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
        return merged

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
        run_env = _base_env()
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
        ref = commit_sha or environment.branch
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

    def _generate_dockerfile(self, environment, context: Path) -> str | None:
        """Dockerfile text for node/python, or None when the repo's own Dockerfile should be used."""
        stack, rt = environment.project.stack, self._runtime(environment)
        port = self._app_port(environment)
        if stack in ("dockerfile", "odoo"):
            return None
        start = (rt.start_command or "").replace("\n", " ")
        if stack == "node":
            version = _digits(environment.project.stack_version, "22").split(".")[0]
            install = rt.install_command or ("npm ci" if (context / "package-lock.json").exists() else "npm install")
            lines = [f"FROM node:{version}-slim AS build", "WORKDIR /app", "COPY . .", f"RUN {install}"]
            if rt.build_command:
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
        lines = [f"FROM python:{version}-slim", "ENV PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1", "WORKDIR /app", "COPY . .", f"RUN {install}"]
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
            self._say(environment, f"Cloning {(commit_sha or environment.branch)[:12]}")
            self._clone(environment, commit_sha, repo)
            rt = self._runtime(environment)
            context = (repo / (rt.root_directory or "").strip("/")).resolve()
            if repo.resolve() not in [context, *context.parents]:
                raise DockerEngineError("The root directory must be inside the repository.")
            self._static_port = None
            text = self._generate_dockerfile(environment, context)
            if text is None:
                dockerfile = (context / (rt.dockerfile_path or "Dockerfile")).resolve()
                if context not in dockerfile.parents and dockerfile != context:
                    raise DockerEngineError("The Dockerfile path must be inside the repository.")
                if not dockerfile.is_file():
                    raise DockerEngineError(f"No Dockerfile found at {rt.dockerfile_path or 'Dockerfile'}.")
            else:
                dockerfile = work / "Dockerfile.runcify"
                dockerfile.write_text(text)
            sha = (commit_sha or "head")[:7]
            image = f"runcify/{_slug(environment)}:{sha}-{int(time.time())}"
            self._say(environment, f"Building image {image.split('/')[-1]}")
            pull = [] if environment.project.pin_base_image else ["--pull"]  # follow the newest patched base image, unless the project pinned the one it has
            code, tail = self._stream(environment, "build", "--progress=plain", *pull, "-t", image, "-f", dockerfile, *self._labels(environment, "image"), context, timeout=self.build_timeout)
            if code != 0:
                raise DockerEngineError("Build failed:\n" + tail[-3000:])
            if environment.project.stack == "odoo" and environment.project.edition == "enterprise":
                image = self._add_enterprise_layer(environment, image, work)
            return image, context
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # -- deploy ----------------------------------------------------------

    def _traefik_labels(self, environment, port: int) -> list[str]:
        hosts = list(environment.domains.values_list("hostname", flat=True))
        if not hosts:
            return []
        slug = _slug(environment)
        rule = " || ".join(f"Host(`{h}`)" for h in hosts)
        pairs = {
            "traefik.enable": "true", "traefik.docker.network": self.proxy_network,
            f"traefik.http.routers.{slug}.rule": rule, f"traefik.http.routers.{slug}.entrypoints": self.entrypoint,
            f"traefik.http.routers.{slug}.tls.certresolver": self.cert_resolver,
            f"traefik.http.services.{slug}.loadbalancer.server.port": str(port),
        }
        args: list[str] = []
        for k, v in pairs.items():
            args += ["--label", f"{k}={v}"]
        return args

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

    def _deploy(self, environment, commit_sha: str) -> DeploymentHandle:
        slug = _slug(environment)
        net = f"{slug}-net"
        self._ensure_network(environment, self.proxy_network)
        self._ensure_network(environment, net)
        self._say(environment, "Preparing database and network")
        self._ensure_database(environment)
        rt = self._runtime(environment)

        image, _ = self._build(environment, commit_sha)
        port = self._static_port or self._app_port(environment)
        old = self._containers(environment, "app", running_only=True)
        name = f"{slug}-{int(time.time())}"

        env_file = tempfile.NamedTemporaryFile("w", prefix="runcify-env-", delete=False)
        try:
            for key, value in self._full_env(environment).items():
                if "\n" in str(value):
                    continue  # docker env files are one line per variable
                env_file.write(f"{key}={value}\n")
            env_file.close()
            run = ["run", "-d", "--name", name, "--network", net, "--network-alias", "app", "--restart", "no",
                   "--env-file", env_file.name, "--security-opt", "no-new-privileges", "--cap-drop", "NET_RAW", "--pids-limit", "1024",
                   "--log-opt", "max-size=10m", "--log-opt", "max-file=3", "-v", f"{slug}-data:/data", *self._labels(environment, "app"),
                   *self._traefik_labels(environment, port)]
            if _memory_mb(environment):
                run += ["--memory", f"{_memory_mb(environment)}m", "--memory-swap", f"{_memory_mb(environment)}m"]
            if _cpus(environment):
                run += ["--cpus", _cpus(environment)]
            if environment.project.stack == "odoo":
                run += ["-v", f"{slug}-filestore:{self._filestore_path(environment)}"]
            if getattr(rt, "migration_command", ""):
                self._say(environment, f"Running migration: {rt.migration_command}")
                self._migrate(environment, image, net, env_file.name, rt.migration_command)
            self._docker(environment, *run, image)
        finally:
            Path(env_file.name).unlink(missing_ok=True)

        self._say(environment, f"Waiting for the new version to answer on port {port}")
        if not self._wait_healthy(environment, name, port, getattr(rt, "health_check_path", "/") or "/"):
            logs = self._out(environment, "logs", "--tail", "60", name, check=False)
            self._docker(environment, "rm", "-f", name, check=False)
            self._docker(environment, "image", "rm", image, check=False)
            raise DockerEngineError(f"The new version did not pass its health check, so the running version was kept. Container output:\n{logs[-2000:]}")

        self._say(environment, "Healthy. Switching traffic and retiring the old version")
        # Cut over: it only restarts on its own now that it is known to be healthy.
        self._docker(environment, "update", "--restart", "unless-stopped", name)
        self._docker(environment, "network", "connect", self.proxy_network, name)
        for old_name in old:
            self._docker(environment, "network", "disconnect", self.proxy_network, old_name, check=False)
        for old_name in old:
            self._docker(environment, "stop", "-t", "15", old_name, check=False, timeout=60)
            self._docker(environment, "rm", old_name, check=False)
        self._prune_images(environment, keep=image)
        return DeploymentHandle(image_ref=image, container_ref=slug)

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
        for name in self._containers(environment, "app") + self._containers(environment, "db"):
            self._docker(environment, "stop", "-t", "15", name, check=False, timeout=60)

    def resume(self, environment) -> None:
        for name in self._containers(environment, "db") + self._containers(environment, "app"):
            self._docker(environment, "start", name, check=False)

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

    def delete(self, environment) -> None:
        slug = _slug(environment)
        for name in self._containers(environment, "app") + self._containers(environment, "db"):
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
        done = self._docker(environment, *args, names[0], check=False, timeout=30)
        for raw in (done.stdout + done.stderr).decode("utf-8", errors="replace").splitlines():
            stamp, _, text = raw.partition(" ")
            try:
                ts = datetime.fromisoformat(stamp.replace("Z", "+00:00")[:32])
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
            except ValueError:
                ts, text = datetime.now(timezone.utc), raw
            lower = text.lower()
            yield LogLine(timestamp=ts, text=text, level="error" if "error" in lower or "traceback" in lower else "warning" if "warn" in lower else "info")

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
            ram_limit_mb=int(_to_bytes(limit) / 1024**2) or _memory_mb(environment), disk_used_gb=0.0,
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
        user = UNPRIVILEGED_SHELL_USER
        if environment.project.stack == "odoo":
            configured = self._out(environment, "inspect", "-f", "{{.Config.User}}", names[0], check=False)
            if configured and configured != "root":
                user = configured
        return ShellTarget(container_ref=names[0], exec_user=user)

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

    def dump_data(self, environment) -> bytes:
        dump = dump_database(environment.project.database, environment.db_url)
        if environment.project.stack != "odoo":
            return dump
        path = self._filestore_path(environment)
        result = self._exec(environment, f"test -d {shlex.quote(path)} && tar -C {shlex.quote(posixpath.dirname(path) or '/')} -czf - {shlex.quote(posixpath.basename(path))} | base64 -w0 || true")
        if result.exit_code != 0:
            raise DockerEngineError(f"Odoo filestore dump failed: {result.output}")
        return json.dumps({
            "version": 1, "stack": "odoo", "database": environment.project.database,
            "database_dump_b64": base64.b64encode(dump).decode("ascii"), "filestore_path": path,
            "filestore_tar_gz_b64": "".join(result.output.split()),
        }).encode("utf-8")

    def restore_data(self, environment, data: bytes) -> None:
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        if not isinstance(payload, dict) or payload.get("stack") != "odoo":
            restore_database(environment.project.database, environment.db_url, data)
            return
        restore_database(environment.project.database, environment.db_url, base64.b64decode(payload.get("database_dump_b64") or ""))
        blob = payload.get("filestore_tar_gz_b64") or ""
        if blob:
            path = payload.get("filestore_path") or self._filestore_path(environment)
            result = self._exec(environment, f"mkdir -p {shlex.quote(posixpath.dirname(path) or '/')} && printf %s {shlex.quote(blob)} | base64 -d | tar -C {shlex.quote(posixpath.dirname(path) or '/')} -xzf -")
            if result.exit_code != 0:
                raise DockerEngineError(f"Odoo filestore restore failed: {result.output}")

    _ODOO_FLAGS = '--db_host="$HOST" --db_port="$PORT" --db_user="$USER" --db_password="$PASSWORD" --database="$DB_NAME"'

    def update_modules(self, environment, modules: list[str]) -> ShellResult:
        if environment.project.stack != "odoo":
            return ShellResult(output="update_modules is only meaningful for the odoo stack", exit_code=1)
        if not modules:
            return ShellResult(output="no modules specified, nothing to update", exit_code=0)
        return self._exec(environment, f"odoo {self._ODOO_FLAGS} -u {shlex.quote(','.join(modules))} --stop-after-init")

    def set_maintenance_mode(self, environment, enabled: bool) -> None:
        environment.maintenance_mode = enabled
        environment.save(update_fields=["maintenance_mode"])

    def neutralize(self, environment) -> ShellResult | None:
        if environment.project.stack == "odoo":
            return self._exec(environment, f"odoo neutralize {self._ODOO_FLAGS}")
        sql = getattr(self._runtime(environment), "staging_scrub_sql", "") or ""
        if not sql.strip():
            return None
        run_sql(environment.project.database, environment.db_url, sql)
        return ShellResult(output="staging_scrub_sql applied", exit_code=0)


def _base_env() -> dict[str, str]:
    import os

    return {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG", "SSH_AUTH_SOCK", "LANG", "TMPDIR")}

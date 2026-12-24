"""DockerEngine logic with Docker itself mocked out (a real-Docker run is in docs/dev/21)."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from deployment_engine.docker_engine import DockerEngine, DockerEngineError, _digits, _slug, _to_bytes


class _Domains(list):
    """Stands in for environment.domains; each entry is a row with the fields the engine reads."""

    def __init__(self, hosts, **fields):
        base = {"kind": "default_subdomain", "dns_ok": False, "ssl_source": "auto", "custom_certificate_pem": ""}
        super().__init__(SimpleNamespace(id=h.replace(".", ""), hostname=h, **{**base, **fields}) for h in hosts)

    def all(self):
        return list(self)

    def filter(self, **_k):
        return self

    def exclude(self, **_k):
        return [d for d in self if d.custom_certificate_pem]


def _env(stack="node", **rt):
    runtime = SimpleNamespace(
        root_directory="", install_command="", build_command="", start_command="npm start", output_directory="",
        app_port=3000, health_check_path="/", migration_command="", dockerfile_path="Dockerfile", **rt,
    )
    project = SimpleNamespace(stack=stack, stack_version="node-22", runtime_config=runtime, database="none", subscription=None, id="p1", source_stack_id=None, pin_base_image=False)
    return SimpleNamespace(
        id="11111111-2222-3333-4444-555555555555", project=project, project_id="p1", kind="production", branch="main",
        server=None, server_id=None, domains=_Domains(["app.example.com", "www.example.com"]), db_ref="", db_url="",
        secrets=SimpleNamespace(all=lambda: []), ram_mb_override=None, cpu_override=None, allow_outgoing_mail=False,
    )


class HelperTests(SimpleTestCase):
    def test_parsers(self):
        self.assertEqual(_digits("node-22", "x"), "22")
        self.assertEqual(_digits("", "3.12"), "3.12")
        self.assertEqual(_to_bytes("512MiB"), 512 * 1024**2)
        self.assertEqual(_to_bytes("1.5GiB"), 1.5 * 1024**3)

    def test_names_are_stable_and_docker_safe(self):
        self.assertEqual(_slug(_env()), "rc-111111112222")


class DockerfileTests(SimpleTestCase):
    def setUp(self):
        self.engine = DockerEngine()

    def test_node_runs_as_non_root_with_chosen_start_command(self):
        with TemporaryDirectory() as d:
            text = self.engine._generate_dockerfile(_env(), Path(d))
        self.assertIn("FROM node:22-slim", text)
        self.assertIn("USER node", text)
        self.assertIn('CMD ["sh", "-c", "npm start"]', text)

    def test_node_uses_lockfile_install_when_present(self):
        with TemporaryDirectory() as d:
            (Path(d) / "package-lock.json").write_text("{}")
            self.assertIn("RUN npm ci", self.engine._generate_dockerfile(_env(), Path(d)))

    def test_static_site_is_served_by_nginx(self):
        env = _env(); env.project.runtime_config.start_command = ""; env.project.runtime_config.output_directory = "dist"
        with TemporaryDirectory() as d:
            text = self.engine._generate_dockerfile(env, Path(d))
        self.assertIn("FROM nginx:alpine", text)
        self.assertEqual(self.engine._static_port, 80)

    def test_python_installs_requirements_and_drops_root(self):
        env = _env("python_flask"); env.project.stack_version = "python-3.12"; env.project.runtime_config.start_command = "gunicorn app:app"
        with TemporaryDirectory() as d:
            (Path(d) / "requirements.txt").write_text("flask")
            text = self.engine._generate_dockerfile(env, Path(d))
        self.assertIn("FROM python:3.12-slim", text)
        self.assertIn("pip install --no-cache-dir -r requirements.txt", text)
        self.assertIn("USER app", text)

    def test_default_build_command_is_skipped_only_when_the_script_does_not_exist(self):
        env = _env("node")
        env.project.runtime_config.build_command = "npm run build"
        for package, expected in (('{"scripts": {"start": "x"}}', False), ('{"scripts": {"build": "tsc"}}', True), ("", True)):
            with TemporaryDirectory() as d:
                if package:
                    (Path(d) / "package.json").write_text(package)
                self.assertEqual("RUN npm run build" in self.engine._generate_dockerfile(env, Path(d)), expected, package)

    def test_dockerfile_and_odoo_stacks_use_the_repos_own_dockerfile(self):
        for stack in ("dockerfile", "odoo"):
            with TemporaryDirectory() as d:
                self.assertIsNone(self.engine._generate_dockerfile(_env(stack), Path(d)))


class RoutingTests(SimpleTestCase):
    def test_traefik_labels_route_every_domain_with_tls(self):
        args = DockerEngine()._traefik_labels(_env(), 3000)
        joined = " ".join(args)
        self.assertIn("Host(`app.example.com`) || Host(`www.example.com`)", joined)
        self.assertIn("tls.certresolver=letsencrypt", joined)
        self.assertIn("loadbalancer.server.port=3000", joined)

    def test_no_domains_means_no_public_route(self):
        env = _env(); env.domains = _Domains([])
        self.assertEqual(DockerEngine()._traefik_labels(env, 3000), [])


    def test_customer_domain_waits_for_dns_and_has_its_own_router_and_certificate(self):
        env = _env()
        env.domains = _Domains(["shop.example.net"], kind="custom")
        self.assertEqual(DockerEngine()._traefik_labels(env, 3000), [])
        env.domains = _Domains(["app.example.com"])
        env.domains.extend(_Domains(["shop.example.net"], kind="custom", dns_ok=True))
        env.domains.extend(_Domains(["own.example.org"], kind="custom", ssl_source="custom"))
        engine = DockerEngine()
        engine.custom_cert_resolver = "http"
        routers = engine._routers(env)
        self.assertEqual(sorted(routers.values()), [(["app.example.com"], "letsencrypt"), (["own.example.org"], ""), (["shop.example.net"], "http")])
        self.assertEqual(len(routers), 3)


class CloneSecurityTests(SimpleTestCase):
    def test_token_is_passed_in_environment_never_in_argv(self):
        env = _env()
        env.project.github_installation = SimpleNamespace(installation_id="123", repo_full_name="o/r")
        seen = []

        def fake_run(args, **kw):
            seen.append((args, kw.get("env") or {}))
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with mock.patch("subprocess.run", fake_run), mock.patch("github_integration.client.installation_access_token", return_value="SECRET-TOKEN"):
            DockerEngine()._clone(env, "abc123", Path("/tmp/x"))
        for args, environ in seen:
            self.assertNotIn("SECRET-TOKEN", " ".join(args))
        self.assertTrue(any("GIT_CONFIG_VALUE_0" in e for _a, e in seen))
        self.assertTrue(all("core.autocrlf=false" in " ".join(a) for a, _e in seen))

    def test_manual_placeholder_installation_is_refused(self):
        env = _env()
        env.project.github_installation = SimpleNamespace(installation_id="manual-x", repo_full_name="o/r")
        with self.assertRaises(DockerEngineError):
            DockerEngine()._clone(env, "abc", Path("/tmp/x"))

    def _clone_with(self, repo="o/r", sha="", branch="main"):
        env = _env()
        env.branch = branch
        env.project.github_installation = SimpleNamespace(installation_id="123", repo_full_name=repo)
        ran = []
        with mock.patch("subprocess.run", lambda args, **kw: ran.append(args) or subprocess.CompletedProcess(args, 0, b"", b"")), \
                mock.patch("github_integration.client.installation_access_token", return_value="t"):
            DockerEngine()._clone(env, sha, Path("/tmp/x"))
        return ran

    def test_a_branch_that_looks_like_a_git_option_is_refused_before_git_runs(self):
        for bad in ("--orphan", "-b", "main..other", "a b", "x;rm -rf /", ""):
            with self.assertRaises(DockerEngineError, msg=repr(bad)):
                self._clone_with(branch=bad)

    def test_ordinary_branch_names_and_commits_are_allowed(self):
        for ok in ("main", "feature/login-v2", "release-1.2.3", "user@fix"):
            self.assertEqual(len(self._clone_with(branch=ok)), 2)
        self.assertEqual(len(self._clone_with(sha="a" * 40)), 2)

    def test_placeholder_commit_builds_the_branch(self):
        self.assertEqual(self._clone_with(sha="0" * 40, branch="release")[1][-1], "release")

    def test_malformed_repository_names_are_refused(self):
        for bad in ("../../etc", "o/r --upload-pack=x", "onlyone", "o/r/extra"):
            with self.assertRaises(DockerEngineError, msg=bad):
                self._clone_with(repo=bad)


class CutoverTests(SimpleTestCase):
    def _engine(self, healthy):
        engine = DockerEngine()
        engine.calls, engine.switch_seconds, engine.mail_guard = [], 0, False

        def docker(environment, *args, **kw):
            engine.calls.append(args)
            return subprocess.CompletedProcess(args, 0, b"", b"")

        engine._docker = docker
        engine._ensure_network = lambda *a, **k: None
        engine._ensure_database = lambda *a, **k: None
        engine._build = lambda env, sha: ("img:1", Path("/tmp"))
        engine._containers = lambda env, role="app", running_only=False: ["old-container"] if role == "app" else []
        engine._wait_healthy = lambda *a, **k: healthy
        engine._prune_images = lambda *a, **k: None
        engine._out = lambda *a, **k: "boom"
        return engine

    def _env(self):
        env = _env(); env.secrets = SimpleNamespace(all=lambda: [])
        return env

    def test_unhealthy_release_is_removed_and_old_container_untouched(self):
        engine = self._engine(healthy=False)
        with self.assertRaises(DockerEngineError):
            engine.deploy(self._env(), "sha")
        verbs = [c[0] for c in engine.calls]
        self.assertIn("rm", verbs)
        self.assertNotIn(("stop", "-t", "15", "old-container"), [c[:4] for c in engine.calls])
        self.assertFalse(any(c[:2] == ("network", "connect") for c in engine.calls))

    def test_healthy_release_joins_proxy_before_old_one_leaves(self):
        engine = self._engine(healthy=True)
        engine.deploy(self._env(), "sha")
        order = [(c[0], c[1] if len(c) > 1 else "") for c in engine.calls]
        self.assertLess(order.index(("network", "connect")), order.index(("stop", "-t")))


class SshKeyTests(SimpleTestCase):
    def _env(self, key="/keys/deploy"):
        env = _env()
        env.server = SimpleNamespace(command_runner="ssh_docker", ssh_user="runcify", hostname_or_ip="203.0.113.9", ssh_port=2200, ssh_key_path=key)
        return env

    def test_remote_server_uses_a_wrapper_that_adds_the_key(self):
        engine = DockerEngine()
        env = self._env()
        self.assertEqual(engine._host_args(env), ["-H", "ssh://runcify@203.0.113.9:2200"])
        environ = engine._ssh_env(env)
        wrapper = Path(environ["PATH"].split(":")[0]) / "ssh"
        text = wrapper.read_text()
        self.assertIn("-i /keys/deploy", text)
        self.assertIn("IdentitiesOnly=yes", text)
        self.assertTrue(wrapper.stat().st_mode & 0o100)

    def test_local_or_keyless_servers_need_no_wrapper(self):
        engine = DockerEngine()
        self.assertIsNone(engine._ssh_env(_env()))
        self.assertIsNone(engine._ssh_env(self._env(key="")))


class NetworkTests(SimpleTestCase):
    def test_a_small_range_of_our_own_is_used_when_docker_has_none_left(self):
        from deployment_engine.docker_engine import free_subnets

        self.assertEqual(list(free_subnets("10.231.0.0/16", ["10.231.0.0/27", "172.17.0.0/16", "fd00::/64"], limit=2)), ["10.231.0.32/28", "10.231.0.48/28"])
        engine, made = DockerEngine(), []

        def docker(environment, *args, **kw):
            if args[1] == "inspect":
                return subprocess.CompletedProcess(args, 1, b"", b"no such network")
            made.append(args)
            subnet = args[3] if "--subnet" in args else ""
            error = {"": b"all predefined address pools have been fully subnetted", "10.231.0.0/28": b"Pool overlaps with other one on this address space"}.get(subnet, b"")
            return subprocess.CompletedProcess(args, 1 if error else 0, b"", error)

        engine._docker, engine._out = docker, lambda *a, **k: ""
        engine._ensure_network(_env(), "x-net")
        self.assertEqual(made[-1], ("network", "create", "--subnet", "10.231.0.16/28", "x-net"))

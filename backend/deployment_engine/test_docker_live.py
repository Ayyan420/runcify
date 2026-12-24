"""
The Docker engine against a REAL Docker daemon and a real Traefik: nothing is mocked except GitHub (a local git folder).

Skipped unless you ask for it, because it needs Docker and a few minutes:

    RUNCIFY_LIVE_DOCKER=1 python manage.py test deployment_engine.test_docker_live

Everything it creates is named rc-* / rclive-* and removed at the end.
To run it against a second machine over SSH, see RUNCIFY_LIVE_SSH below.
"""

import json
import os
import shutil
import ssl
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase

from billing.models import Plan, Subscription
from deployment_engine.docker_engine import DockerEngine, DockerEngineError, _slug
from environments.models import Domain, Environment, Secret
from infrastructure.models import Server
from projects.models import GitHubInstallation, Project, ProjectRuntimeConfig
from projects.serializers import runtime_defaults_for_stack
from workspaces.models import Workspace

LIVE = os.environ.get("RUNCIFY_LIVE_DOCKER") == "1"
SSH = os.environ.get("RUNCIFY_LIVE_SSH", "")  # user@host:port:/path/to/key -> deploy to that machine instead of this one
TAG = os.environ.get("RUNCIFY_LIVE_TAG", "0")  # a digit, so that several test runs can go side by side
PROXY_NET, CERTS, PROXY = f"rclive{TAG}-proxy", f"rclive{TAG}-dynamic", f"rclive{TAG}-traefik"
HTTPS_PORT = 18443 + int(TAG)

NODE_APP = """
const http = require('http'), fs = require('fs');
http.createServer((q, r) => {
  if (q.url === '/env') return r.end(JSON.stringify({color: process.env.COLOR || '', db: !!process.env.DATABASE_URL, uid: process.getuid()}));
  if (q.url === '/file') return r.end(fs.existsSync('/data/note') ? fs.readFileSync('/data/note') : 'none');
  if (q.url.startsWith('/write/')) { fs.writeFileSync('/data/note', q.url.slice(7)); return r.end('ok'); }
  r.end('VERSION');
}).listen(process.env.PORT);
"""
PY_APP = """
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"VERSION")
    def log_message(self, *a): print("request", self.path, flush=True)
HTTPServer(("0.0.0.0", int(os.environ["PORT"])), H).serve_forever()
"""


def sh(*args, **kw):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kw)


@unittest.skipUnless(LIVE, "set RUNCIFY_LIVE_DOCKER=1 to run against a real Docker")
class LiveDockerTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root = Path(tempfile.mkdtemp(prefix="rclive-git-"))
        cls.engine = DockerEngine()
        cls.engine.git_base_url = f"file://{cls.root}"
        cls.engine.proxy_network, cls.engine.certs_volume, cls.engine.health_timeout, cls.engine.guard_name = PROXY_NET, CERTS, 60, f"live{TAG}"
        if not SSH:
            sh("docker", "rm", "-f", PROXY)
            sh("docker", "network", "create", PROXY_NET)
            done = sh("docker", "run", "-d", "--name", PROXY, "--network", PROXY_NET, "-p", f"127.0.0.1:{HTTPS_PORT}:443",
                      "-v", "/var/run/docker.sock:/var/run/docker.sock:ro", "-v", f"{CERTS}:/dynamic:ro", "traefik:v3.6",
                      "--providers.docker=true", "--providers.docker.exposedByDefault=false", "--providers.file.directory=/dynamic", "--providers.file.watch=true",
                      "--entrypoints.websecure.address=:443", "--serversTransport.forwardingTimeouts.dialTimeout=1s", "--log.level=ERROR")
            assert done.returncode == 0, done.stderr

    @classmethod
    def tearDownClass(cls):
        if not SSH:
            sh("docker", "rm", "-f", PROXY)
            sh("docker", "network", "rm", PROXY_NET)
            sh("docker", "volume", "rm", "-f", CERTS)
        shutil.rmtree(cls.root, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        owner = get_user_model().objects.create_user("live@example.com", "password12345")
        self.ws = Workspace.objects.create(name="W", owner=owner)
        self.server = None
        if SSH:
            user, rest = SSH.split("@", 1)
            host, port, key = rest.split(":", 2)
            self.server = Server.objects.create(name="second", provider="other", region="far", hostname_or_ip=host, total_cpu=4, total_ram_mb=8192, total_disk_gb=50,
                                                command_runner="ssh_docker", ssh_user=user, ssh_port=int(port), ssh_key_path=key)
        self.made = []

    def tearDown(self):
        for env in self.made:
            try:
                self.engine.delete(env)
            except DockerEngineError:
                pass

    # -- helpers ----------------------------------------------------------

    def commit(self, repo: str, files: dict, branch="main") -> str:
        path = self.root / repo
        git = ["git", "-C", str(path), "-c", "user.email=t@example.com", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        if not path.exists():
            path.mkdir(parents=True)
            sh("git", "init", "-q", str(path))
            sh("git", "-C", str(path), "symbolic-ref", "HEAD", f"refs/heads/{branch}")
        for name, text in files.items():
            (path / name).parent.mkdir(parents=True, exist_ok=True)
            (path / name).write_text(text)
        sh(*git, "add", "-A")
        done = sh(*git, "commit", "-q", "-m", "x")
        assert done.returncode == 0, done.stderr + done.stdout
        return sh(*git, "rev-parse", "HEAD").stdout.strip()

    def project(self, stack, database="none", version="", ram=256, **runtime):
        project = Project.objects.create(workspace=self.ws, name=f"{stack}-{database}", stack=stack, stack_version=version, database=database)
        repo = f"acme/{stack}-{database}-{len(self.made)}"
        GitHubInstallation.objects.create(project=project, installation_id="42", repo_full_name=repo)
        plan = Plan.objects.create(name="Live", stack=stack, production_cpu=1, production_ram_mb=ram, production_workers=0, staging_cpu=1, staging_ram_mb=ram, storage_gb=5,
                                   included_staging_count=1, backup_retention_daily=1, backup_retention_weekly=1, scheduled_backups_per_day=1,
                                   price_monthly_cents=0, price_annual_cents=0)
        Subscription.objects.create(project=project, plan=plan, status="active")
        ProjectRuntimeConfig.objects.update_or_create(project=project, defaults={**runtime_defaults_for_stack(stack), "health_check_path": "/", **runtime})
        project = Project.objects.get(pk=project.pk)
        return project, repo

    def environment(self, project, kind="production", branch="main", host=None):
        env = Environment.objects.create(project=project, kind=kind, branch=branch, server=self.server)
        Domain.objects.create(environment=env, hostname=host or f"{_slug(env)}.live.test")
        self.made.append(env)
        return env

    def docker(self, env, *args):
        return self.engine._out(env, *args)

    def inside(self, env, path="/") -> str:
        """Asks the running app from its own network, as a neighbour container would."""
        name = self.engine._containers(env, "app", running_only=True)[0]
        port = self.engine._container_port(env, name)
        return self.docker(env, "run", "--rm", "--network", f"container:{name}", self.engine.probe_image, "-s", f"http://127.0.0.1:{port}{path}")

    def public(self, host, path="/", tries=20):
        """(status, body, certificate) through Traefik on its HTTPS port."""
        import http.client
        import socket

        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        last = (0, "", b"")
        for _ in range(tries):
            try:
                raw = socket.create_connection(("127.0.0.1", HTTPS_PORT), 5)
                tls = context.wrap_socket(raw, server_hostname=host)
                conn = http.client.HTTPConnection(host)
                conn.sock = tls
                conn.request("GET", path, headers={"Host": host})
                res = conn.getresponse()
                last = (res.status, res.read().decode(), tls.getpeercert(True))
                conn.close()
                if last[0] == 200:
                    return last
            except OSError:
                pass
            time.sleep(0.5)
        return last

    # -- the tests --------------------------------------------------------

    def test_node_postgres_whole_life(self):
        project, repo = self.project("node", "postgres", "node-22", start_command="node app.js", app_port=3000)
        env = self.environment(project)
        first = self.commit(repo, {"app.js": NODE_APP.replace("VERSION", "one"), "package.json": '{"name":"a","version":"1.0.0"}'})
        Secret.objects.create(environment=env, key="COLOR", value="red")
        host = env.domains.first().hostname

        self.engine.deploy(env, "0" * 40)  # the platform's "no commit known yet" value builds the branch
        self.assertEqual(self.inside(env), "one")
        self.assertEqual(json.loads(self.inside(env, "/env")), {"color": "red", "db": True, "uid": 1000})
        if not SSH:
            self.assertEqual(self.public(host)[:2], (200, "one"))

        # a broken release leaves the running one alone
        bad = self.commit(repo, {"app.js": "throw new Error('no such setting: PAYMENT_KEY')"})
        with self.assertRaisesRegex(DockerEngineError, "PAYMENT_KEY"):  # and says why
            self.engine.deploy(env, bad)
        self.assertEqual(self.inside(env), "one")
        self.assertEqual(len(self.engine._containers(env)), 1)

        # a good one replaces it
        second = self.commit(repo, {"app.js": NODE_APP.replace("VERSION", "two")})
        self.engine.deploy(env, second)
        self.assertEqual(self.inside(env), "two")

        # data: database and files, dump -> change -> restore
        db = self.engine._database(env)
        db.sql("CREATE TABLE notes (id int primary key, t text); INSERT INTO notes VALUES (1, 'kept');")
        self.inside(env, "/write/before")
        dump = self.engine.dump_data(env)
        db.sql("DELETE FROM notes; CREATE TABLE extra (id int);")
        self.inside(env, "/write/after")
        self.engine.restore_data(env, dump)
        rows = self.docker(env, "exec", env.db_ref, "psql", "-U", "app", "-d", _slug(env).replace("-", "_"), "-tAc",
                           "SELECT t || (SELECT count(*) FROM pg_tables WHERE tablename='extra') FROM notes")
        self.assertEqual(rows, "kept0")  # the row is back and the table made later is gone
        self.assertEqual(self.inside(env, "/file"), "before")

        # a damaged file changes nothing
        with self.assertRaisesRegex(Exception, "not changed"):
            db.restore(b"CREATE TABLE a (id int);\nCOPY nowhere (id) FROM stdin;\n1\n\\.\n")
        db.sql("SELECT t FROM notes")

        # new variables without a build
        images = self.docker(env, "image", "ls", "-q", "--filter", f"label=runcify.env={env.id}")
        env.secrets.update()
        secret = env.secrets.get(key="COLOR")
        secret.value = "blue"
        secret.save()
        self.engine.release(env)
        self.assertEqual(json.loads(self.inside(env, "/env"))["color"], "blue")
        self.assertEqual(self.docker(env, "image", "ls", "-q", "--filter", f"label=runcify.env={env.id}"), images)
        self.assertEqual(self.inside(env, "/file"), "before")

        # the shell is the app's own user, on whichever server the app runs
        target = self.engine.shell_target(env)
        done = subprocess.run([a for a in target.command("id -u; echo x > /data/shell && cat /data/shell") if a != "-it"], env=target.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(done.stdout.split(), ["1000", "x"], done.stderr)

        # logs, numbers, sleep, backup while asleep, wake
        self.assertGreater(self.engine.get_metrics(env).ram_used_mb, 0)
        self.assertTrue(self.engine.inspect(env).healthy)
        self.engine.stop(env)
        self.assertFalse(self.engine.inspect(env).running)
        self.assertFalse(self.engine._containers(env, "db", running_only=True), "the database still runs after a stop")
        self.assertIn(b"files_tar_gz_b64", self.engine.dump_data(env))
        self.assertFalse(self.engine._containers(env, "db", running_only=True), "a backup of a sleeping project left its database running")
        self.engine.resume(env)
        self.assertTrue(self.engine.inspect(env).running)

        # a copy for staging gets the data, with a database of its own
        staging = self.environment(project, "staging")
        self.engine.deploy(staging, first)
        self.engine.restore_data(staging, dump)
        self.assertEqual(self.inside(staging, "/file"), "before")
        self.assertNotEqual(staging.db_ref, env.db_ref)

        # deleted means gone, and it can be created again (the move to another server does this)
        self.engine.delete(env)
        env.refresh_from_db()
        self.assertEqual((env.db_ref, env.db_url), ("", ""))
        for thing in ("container", "volume", "network"):
            left = self.docker(env, thing, "ls", *(["-a"] if thing == "container" else []), "--format", "{{.Name}}" if thing != "container" else "{{.Names}}", "--filter", f"name={_slug(env)}")
            self.assertEqual(left, "", thing)
        self.engine.deploy(env, second)
        self.engine.restore_data(env, dump)
        self.assertEqual(self.inside(env, "/file"), "before")

    def _database_round_trip(self, stack, database, write, read, expect, **runtime):
        project, repo = self.project(stack, database, "3.12" if stack != "node" else "node-22", **runtime)
        env = self.environment(project)
        self.commit(repo, {"app.py": PY_APP.replace("VERSION", database), "requirements.txt": ""})
        self.engine.deploy(env, "")
        self.assertEqual(self.inside(env), database)

        def query(command):
            return self.docker(env, "exec", env.db_ref, "sh", "-c", command)

        query(write.format(value="kept"))
        dump = self.engine.dump_data(env)
        query(write.format(value="changed"))
        self.engine.restore_data(env, dump)
        for _ in range(20):
            value = self.engine._docker(env, "exec", env.db_ref, "sh", "-c", read, check=False).stdout.decode().strip()
            if value == expect:
                break
            time.sleep(1)
        self.assertEqual(value, expect)
        self.assertIn("request /", "\n".join(line.text for line in self.engine.stream_logs(env, None)))
        return env

    def test_python_mysql(self):
        sql = 'mysql -uapp -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -N -e "{}" 2>/dev/null'
        self._database_round_trip("python_fastapi", "mysql", sql.format("CREATE TABLE IF NOT EXISTS n (id int primary key, t text); REPLACE INTO n VALUES (1, '{value}')"),
                                  sql.format("SELECT t FROM n"), "kept", start_command="python app.py", app_port=8000, ram=512)

    def test_flask_mariadb(self):
        sql = 'mariadb -uapp -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -N -e "{}"'
        self._database_round_trip("python_flask", "mariadb", sql.format("CREATE TABLE IF NOT EXISTS n (id int primary key, t text); REPLACE INTO n VALUES (1, '{value}')"),
                                  sql.format("SELECT t FROM n"), "kept", start_command="python app.py", app_port=8000)

    def test_django_mongodb(self):
        shell = 'mongosh --quiet -u app -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin shop --eval \'{}\''
        self._database_round_trip("python_django", "mongodb", shell.format('db.n.replaceOne({{_id:1}},{{t:"{value}"}},{{upsert:true}})'),
                                  shell.format("db.n.findOne({_id:1}).t"), "kept", start_command="python app.py", app_port=8000, migration_command="echo migrated")

    def test_python_valkey(self):
        self._database_round_trip("python_fastapi", "valkey", "valkey-cli set k {value}", "valkey-cli get k", "kept", start_command="python app.py", app_port=8000)

    @unittest.skipUnless(os.environ.get("RUNCIFY_LIVE_ODOO"), "set RUNCIFY_LIVE_ODOO to a version, e.g. 18 (a large image and several minutes)")
    def test_odoo_with_an_own_module(self):
        from environments import odoo_tasks

        version = os.environ["RUNCIFY_LIVE_ODOO"]
        project, repo = self.project("odoo", "postgres", version, ram=2048)
        self.engine.health_timeout = 420
        env = self.environment(project)
        self.commit(repo, {
            "Dockerfile": odoo_tasks._ODOO_DOCKERFILE_TEMPLATE.format(version=version), "runcify-entrypoint.sh": odoo_tasks._ODOO_ENTRYPOINT_PATH.read_text(),
            "runcify.yaml": "install: [shop_note]\n", "addons/shop_note/__init__.py": "",
            "addons/shop_note/__manifest__.py": "{'name': 'Shop note', 'version': '1.0', 'depends': ['base'], 'data': ['data.xml'], 'license': 'LGPL-3'}",
            "addons/shop_note/data.xml": '<odoo><record id="p" model="res.partner"><field name="name">From my module</field></record></odoo>',
        })
        self.engine.deploy(env, "")
        db = _slug(env).replace("-", "_")

        def query(e, sql):
            return self.docker(e, "exec", e.db_ref, "psql", "-U", "app", "-d", _slug(e).replace("-", "_"), "-tAc", sql)

        self.assertEqual(query(env, "SELECT state FROM ir_module_module WHERE name='shop_note'"), "installed")
        self.assertEqual(query(env, "SELECT count(*) FROM res_partner WHERE name='From my module'"), "1")

        # an attachment on disk, a mail server and a scheduled job, as a live shop has them
        app = self.engine._containers(env, "app", running_only=True)[0]
        self.docker(env, "exec", app, "sh", "-c", f"mkdir -p /var/lib/odoo/filestore/{db}/ab && echo picture > /var/lib/odoo/filestore/{db}/ab/abcdef")
        query(env, "INSERT INTO ir_mail_server (name, smtp_host, smtp_encryption, smtp_authentication, active, sequence) VALUES ('live', 'smtp.example.com', 'none', 'login', true, 1)")
        updated = self.engine.update_modules(env, ["shop_note"])
        self.assertEqual(updated.exit_code, 0, updated.output[-1500:])

        dump = self.engine.dump_data(env)
        staging = self.environment(project, "staging")
        self.engine.deploy(staging, "")
        self.engine.restore_data(staging, dump)
        result = self.engine.neutralize(staging)
        self.assertEqual(result.exit_code, 0, result.output[-1500:])
        app, db = self.engine._containers(staging, "app", running_only=True)[0], _slug(staging).replace("-", "_")
        self.assertEqual(self.docker(staging, "exec", app, "cat", f"/var/lib/odoo/filestore/{db}/ab/abcdef"), "picture")
        self.assertEqual(query(staging, "SELECT count(*) FROM ir_mail_server WHERE active AND smtp_host = 'smtp.example.com'"), "0")
        self.assertEqual(query(staging, "SELECT value FROM ir_config_parameter WHERE key='database.is_neutralized'").lower(), "true")
        self.assertEqual(query(env, "SELECT count(*) FROM ir_mail_server WHERE active AND smtp_host = 'smtp.example.com'"), "1")  # production untouched

    def test_worker_and_scheduler_run_next_to_the_app(self):
        """Each writes into the shared /data folder, so the app can show that it ran, with the project's variables."""
        project, repo = self.project("node", version="node-22", start_command="node app.js", app_port=3000,
                                     worker_command='while true; do echo "worker $COLOR" > /data/note; echo tick; sleep 1; done', scheduler_command="echo planned; sleep 1000")
        env = self.environment(project)
        self.commit(repo, {"app.js": NODE_APP.replace("VERSION", "x"), "package.json": '{"name":"a","version":"1.0.0"}'})
        Secret.objects.create(environment=env, key="COLOR", value="red")
        self.engine.deploy(env, "")
        time.sleep(3)
        self.assertEqual(self.inside(env, "/file").strip(), "worker red")
        self.assertEqual([len(self.engine._containers(env, r, running_only=True)) for r in ("worker", "scheduler")], [1, 1])
        logs = [line.text for line in self.engine.stream_logs(env, None)]
        self.assertIn("[worker] tick", logs)
        self.assertIn("[scheduler] planned", logs)

        project.runtime_config.scheduler_command = ""
        project.runtime_config.save()
        env = Environment.objects.get(pk=env.pk)
        self.engine.release(env)  # one worker again, not two, and no scheduler any more
        self.assertEqual([len(self.engine._containers(env, r)) for r in ("worker", "scheduler")], [1, 0])
        self.engine.stop(env)
        self.assertEqual(self.engine._app_side(env, running_only=True), [])
        self.engine.resume(env)
        self.assertEqual(len(self.engine._app_side(env, running_only=True)), 2)
        self.engine.delete(env)
        self.assertEqual(self.engine._app_side(env), [])

    def test_static_site_and_own_dockerfile(self):
        project, repo = self.project("node", version="node-22", build_command="mkdir -p dist && echo built > dist/index.html", output_directory="dist", start_command="")
        env = self.environment(project)
        self.commit(repo, {"package.json": '{"name":"s","version":"1.0.0"}'})
        self.engine.deploy(env, "")
        self.assertEqual(self.inside(env), "built")

        project, repo = self.project("dockerfile", app_port=80, start_command="")
        env = self.environment(project)
        self.commit(repo, {"Dockerfile": "FROM nginx:alpine\nRUN echo mine > /usr/share/nginx/html/index.html\n"})
        self.engine.deploy(env, "")
        self.assertEqual(self.inside(env), "mine")
        target = self.engine.shell_target(env)  # Alpine: no bash, and the image runs as root
        done = subprocess.run([a for a in target.command("id -u") if a != "-it"], env=target.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(done.stdout.strip(), "65534", done.stderr)

        # an own Dockerfile that runs as another user can still write to /data
        self.commit(repo, {"Dockerfile": "FROM nginx:alpine\nRUN adduser -D shop && sed -i 's/listen  *80/listen 8080/' /etc/nginx/conf.d/default.conf && chown -R shop /var/cache/nginx /run\nUSER shop\n"})
        project.runtime_config.app_port = 8080
        project.runtime_config.save()
        self.engine.deploy(Environment.objects.get(pk=env.pk), "")
        self.assertEqual(self.docker(env, "exec", self.engine._containers(env, "app", running_only=True)[0], "sh", "-c", "echo ok > /data/x; cat /data/x"), "ok")

    @unittest.skipIf(SSH, "the proxy runs on this machine")
    def test_custom_domains_and_uploaded_certificate(self):
        project, repo = self.project("node", version="node-22", start_command="node app.js", app_port=3000)
        env = self.environment(project)
        self.commit(repo, {"app.js": NODE_APP.replace("VERSION", "hello"), "package.json": '{"name":"a","version":"1.0.0"}'})
        self.engine.deploy(env, "")
        custom = Domain.objects.create(environment=env, hostname="shop.customer.test", kind="custom")
        self.engine.release(env)
        self.assertEqual(self.public("shop.customer.test", tries=4)[0], 404)  # DNS not checked yet: not served
        custom.dns_ok = True
        custom.save()
        self.engine.release(env)
        self.assertEqual(self.public("shop.customer.test")[:2], (200, "hello"))

        key, crt = self.root / "k.pem", self.root / "c.pem"
        sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt), "-days", "2", "-subj", "/CN=shop.customer.test", "-addext", "subjectAltName=DNS:shop.customer.test")
        custom.custom_certificate_pem, custom.custom_private_key_pem, custom.ssl_source = crt.read_text(), key.read_text(), "custom"
        custom.save()
        self.engine.release(env)
        want = ssl.PEM_cert_to_DER_cert(crt.read_text())
        for _ in range(20):
            status, body, served = self.public("shop.customer.test")
            if served == want:
                break
            time.sleep(0.5)
        self.assertEqual((status, body), (200, "hello"))
        self.assertEqual(served, want, "Traefik must serve the uploaded certificate")

    def test_traffic_never_drops_during_a_release(self):
        if SSH:
            self.skipTest("the proxy runs on this machine")
        import threading

        project, repo = self.project("node", version="node-22", start_command="node app.js", app_port=3000)
        env = self.environment(project)
        self.commit(repo, {"app.js": NODE_APP.replace("VERSION", "up"), "package.json": '{"name":"a","version":"1.0.0"}'})
        self.engine.deploy(env, "")
        host = env.domains.first().hostname
        self.assertEqual(self.public(host)[0], 200)
        results, stop = [], threading.Event()

        def visitor():
            while not stop.is_set():
                results.append(self.public(host, tries=1)[0])
                time.sleep(0.05)

        thread = threading.Thread(target=visitor)
        thread.start()
        try:
            self.engine.release(env)
            time.sleep(2)
        finally:
            stop.set()
            thread.join()
        failed = [r for r in results if r != 200]
        self.assertEqual(failed, [], f"{len(failed)} of {len(results)} requests failed while switching")

    # -- what a staging may do, versions, build variables, own-source stacks ----

    SAFE_APP = """
const http = require('http'), net = require('net'), fs = require('fs');
const dial = (host, port) => new Promise(ok => { const s = net.connect({host, port, timeout: 4000}); const end = v => { s.destroy(); ok(v); };
  s.on('connect', () => end('open')); s.on('timeout', () => end('timeout')); s.on('error', e => end(e.code)); });
http.createServer(async (q, r) => {
  if (q.url === '/env') return r.end(JSON.stringify({mail: process.env.DISABLE_EMAIL || '', built: fs.existsSync('built.txt') ? fs.readFileSync('built.txt', 'utf8').trim() : '', secret: process.env.HIDDEN || ''}));
  if (q.url.startsWith('/dial/')) { const [h, p] = q.url.slice(6).split(':'); return r.end(await dial(h, +p)); }
  r.end('VERSION');
}).listen(process.env.PORT);
"""

    def test_staging_cannot_reach_mail_servers_and_production_can(self):
        project, repo = self.project("node", version="node-22")
        self.commit(repo, {"server.js": self.SAFE_APP, "package.json": json.dumps({"scripts": {"start": "node server.js"}})})
        sh("git", "-C", str(self.root / repo), "branch", "-f", "stage")
        prod, stage = self.environment(project), self.environment(project, kind="staging", branch="stage")
        sha = sh("git", "-C", str(self.root / repo), "rev-parse", "HEAD").stdout.strip()
        mail = f"rclive{TAG}-mail"
        sh("docker", "rm", "-f", mail)
        self.engine.deploy(prod, sha)
        self.engine.deploy(stage, sha)
        self.docker(prod, "run", "-d", "--name", mail, "--network", PROXY_NET, "busybox:1.36", "sh", "-c", "for p in 25 587 8080; do (while :; do echo hi | nc -l -p $p; done) & done; wait")
        try:
            ip = self.docker(prod, "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", mail)
            rules = self.docker(prod, "run", "--rm", "--network", "host", "--cap-add", "NET_ADMIN", self.engine._GUARD_IMAGE, "sh", "-c", "iptables-nft -S DOCKER-USER; iptables-legacy -S DOCKER-USER 2>/dev/null; true")
            subnet = lambda env: self.docker(env, "network", "inspect", "-f", "{{range .IPAM.Config}}{{.Subnet}}{{end}}", f"{_slug(env)}-net")
            self.assertIn(subnet(stage), rules)
            self.assertNotIn(subnet(prod), rules)
            self.assertEqual(json.loads(self.inside(stage, "/env"))["mail"], "1")
            self.assertEqual(json.loads(self.inside(prod, "/env"))["mail"], "")
            self.assertNotEqual(self.inside(stage, "/dial/smtp.gmail.com:587"), "open")
            self.assertEqual(self.inside(stage, "/dial/github.com:443"), "open")  # everything else still works
            print("  production to a mail port outside:", self.inside(prod, "/dial/smtp.gmail.com:587"), "| mail container", ip)
            stage.allow_outgoing_mail = True
            stage.save()
            self.assertTrue(self.engine.guard_mail(stage))
            rules = self.docker(prod, "run", "--rm", "--network", "host", "--cap-add", "NET_ADMIN", self.engine._GUARD_IMAGE, "sh", "-c", "iptables-nft -S DOCKER-USER; iptables-legacy -S DOCKER-USER 2>/dev/null; true")
            self.assertNotIn(subnet(stage), rules)
        finally:
            sh("docker", "rm", "-f", mail)

    def test_an_app_cannot_open_connections_to_the_app_of_another_customer(self):
        project, repo = self.project("node", version="node-22")
        sha = self.commit(repo, {"server.js": self.SAFE_APP.replace("VERSION", "neighbour"), "package.json": json.dumps({"scripts": {"start": "node server.js"}})})
        env, other = self.environment(project), f"rclive{TAG}-other"
        self.engine.deploy(env, sha)
        self.docker(env, "run", "-d", "--name", other, "--network", PROXY_NET, "busybox:1.36", "sh", "-c", "mkdir /w; echo hi > /w/index.html; httpd -f -p 8080 -h /w")
        try:
            address = lambda name: self.docker(env, "inspect", "-f", '{{(index .NetworkSettings.Networks "%s").IPAddress}}' % PROXY_NET, name)
            app = self.engine._containers(env, "app")[0]
            port = self.engine._app_port(env)
            self.assertEqual(self.inside(env, f"/dial/{address(other)}:8080"), "ECONNREFUSED")
            self.assertEqual(self.inside(env, "/dial/github.com:443"), "open")
            self.assertEqual(self.docker(env, "exec", other, "wget", "-qO-", "-T", "5", f"http://{address(app)}:{port}/"), "neighbour")  # the way visitors come in
            self.docker(env, "restart", "-t", "1", app)  # it starts by itself after a crash or a reboot, without the rule
            self.assertTrue(self.engine.guard_neighbours(env))
            time.sleep(3)
            self.assertEqual(self.inside(env, f"/dial/{address(other)}:8080"), "ECONNREFUSED")
        finally:
            sh("docker", "rm", "-f", other)

    def test_public_values_are_built_in_secrets_are_not_and_versions_come_back(self):
        project, repo = self.project("node", version="node-22", build_command="node -e \"require('fs').writeFileSync('built.txt', (process.env.VITE_NAME||'')+'|'+(process.env.HIDDEN||''))\"")
        package = json.dumps({"scripts": {"start": "node server.js"}})
        first = self.commit(repo, {"server.js": self.SAFE_APP.replace("VERSION", "one"), "package.json": package})
        env = self.environment(project)
        Secret.objects.create(environment=env, key="VITE_NAME", value="My shop's $name")
        Secret.objects.create(environment=env, key="HIDDEN", value="s3cret-value")
        old = self.engine.deploy(env, first)
        got = json.loads(self.inside(env, "/env"))
        self.assertEqual((got["built"], got["secret"]), ("My shop's $name|", "s3cret-value"))
        self.assertNotIn("s3cret-value", self.docker(env, "history", "--no-trunc", old.image_ref))
        second = self.commit(repo, {"server.js": self.SAFE_APP.replace("VERSION", "two")})
        self.engine.deploy(env, second)
        self.assertEqual(self.inside(env), "two")
        started = time.time()
        self.assertIsNotNone(self.engine.reuse(env, old.image_ref))
        self.assertEqual(self.inside(env), "one")
        print(f"  back to the first version in {time.time() - started:.0f}s")
        self.assertIsNone(self.engine.reuse(env, "runcify/rc-000000000000:gone"))

    def test_own_source_stack_carries_the_customers_code(self):
        from branding.models import SourceStack

        self.commit("me/product", {"Dockerfile": "FROM python:3.13-slim\nWORKDIR /srv\nCOPY app.py .\nRUN useradd -u 1500 app && mkdir /srv/addons && chown app /srv/addons\nUSER app\nCMD [\"python\", \"app.py\"]\n",
                                   "app.py": PY_APP.replace('b"VERSION"', 'open("/srv/addons/hello.txt", "rb").read()')}, branch="release")
        project, repo = self.project("dockerfile", app_port=8000)
        project.source_stack = SourceStack.objects.create(key="product", label="Product", repo_full_name="me/product", versions={"2.0": "release"}, addons_path="/srv/addons", app_port=8000)
        project.stack_version = "2.0"
        project.save()
        sha = self.commit(repo, {"hello.txt": "from the customer"})
        env = self.environment(project)
        self.engine.deploy(env, sha)
        self.assertEqual(self.inside(env), "from the customer")
        bases = lambda: self.docker(env, "image", "ls", "--filter", "label=runcify.source=product", "--format", "{{.Repository}}:{{.Tag}}").split()
        source = [b for b in bases() if b.startswith("runcify/source-product")]
        try:
            self.assertEqual(len(source), 1)
            self.engine.deploy(env, self.commit(repo, {"hello.txt": "again"}))
            self.assertEqual(self.inside(env), "again")
            self.assertEqual([b for b in bases() if b.startswith("runcify/source-product")], source)  # built once
        finally:
            self.engine.delete(env)
            for image in source:
                sh("docker", "rmi", "-f", image)

    def test_load_of_the_whole_machine(self):
        load = self.engine.host_load(self.server)
        self.assertEqual(set(load), {"cpu", "ram", "disk"})
        for value in load.values():
            self.assertTrue(0 <= value <= 100, load)
        print("  ", load)

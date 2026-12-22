"""
Proves the Docker engine works on THIS machine, end to end, with no GitHub account:
builds a tiny app from a temporary git repository, deploys it, redeploys
(blue/green), pushes a deliberately broken release and checks the old version
keeps serving, round-trips a Postgres backup, then removes everything.

    python manage.py engine_selftest
"""

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

GOOD = 'FROM python:3.12-alpine\nWORKDIR /app\nRUN echo ok > index.html && adduser -D app && chown -R app /app\nUSER app\nEXPOSE 8000\nCMD ["python","-m","http.server","8000"]\n'
BAD = GOOD.rsplit("CMD", 1)[0] + 'CMD ["sh","-c","echo boom; exit 1"]\n'


class Command(BaseCommand):
    help = "End-to-end test of the Docker engine against the local Docker daemon."

    def handle(self, *args, **opts):
        if not shutil.which("docker") or not shutil.which("git"):
            raise CommandError("docker and git must be installed.")
        work = Path(tempfile.mkdtemp(prefix="runcify-selftest-"))
        repo = work / "selftest" / "app"
        repo.mkdir(parents=True)
        os.environ["RUNCIFY_GIT_BASE_URL"] = f"file://{work}"
        os.environ["DEPLOY_HEALTH_TIMEOUT_SECONDS"] = "30"
        git = lambda *a: subprocess.check_output(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *a], stderr=subprocess.DEVNULL).decode().strip()  # noqa: E731
        git("init", "-q")
        git("checkout", "-q", "-b", "main")

        def commit(text):
            (repo / "Dockerfile").write_text(text)
            git("add", ".")
            git("commit", "-qm", "x", "--allow-empty")
            return git("rev-parse", "HEAD")

        from django.contrib.auth import get_user_model
        from deployment_engine.docker_engine import DockerEngine, DockerEngineError
        from environments.models import Domain, Environment
        from projects.models import GitHubInstallation, Project
        from workspaces.models import Workspace

        tag = uuid.uuid4().hex[:8]
        user = get_user_model().objects.create_user(f"selftest-{tag}@example.invalid")
        ws = Workspace.objects.create(name="selftest", owner=user)
        project = Project.objects.create(workspace=ws, name=f"selftest-{tag}", stack="dockerfile", stack_version="", database="postgres")
        GitHubInstallation.objects.create(project=project, installation_id="local", repo_full_name="selftest/app")
        env = Environment.objects.create(project=project, kind="production", branch="main")
        Domain.objects.create(environment=env, hostname=f"selftest-{tag}.localtest.me")
        engine = DockerEngine()
        steps = []

        def step(name, ok, detail=""):
            steps.append(ok)
            self.stdout.write((self.style.SUCCESS("  pass  ") if ok else self.style.ERROR("  FAIL  ")) + name + (f"  ({detail})" if detail else ""))

        try:
            started = time.time()
            engine.deploy(env, commit(GOOD))
            env.refresh_from_db()
            first = engine._containers(env, "app")
            step("first deploy builds, starts and passes its health check", bool(first), f"{time.time() - started:.0f}s")
            from environments import buildlog

            log = buildlog.read(env.id)
            step("live build log captured the build output", log["done"] and log["ok"] and any("Building image" in l for l in log["lines"]), f"{len(log['lines'])} lines")
            step("database container provisioned and URL injected", bool(env.db_url) and bool(engine._containers(env, "db")))
            engine.deploy(env, commit(GOOD + "# v2\n"))
            second = engine._containers(env, "app")
            step("redeploy replaces the old container (blue/green)", len(second) == 1 and second != first)
            try:
                engine.deploy(env, commit(BAD))
                step("broken release is rejected", False)
            except DockerEngineError:
                step("broken release is rejected", True)
            step("old version kept serving after the failed release", engine._containers(env, "app") == second and engine.inspect(env).healthy)
            db = env.db_url.rsplit("/", 1)[1]
            psql = lambda sql: subprocess.check_output(["docker", "exec", env.db_ref, "psql", "-U", "app", "-d", db, "-tAc", sql]).decode().strip()  # noqa: E731
            psql("create table t(x int); insert into t values (42)")
            dump = engine.dump_data(env)
            psql("drop table t")
            engine.restore_data(env, dump)
            step("database backup and restore round-trips", psql("select x from t") == "42")
            step("logs and metrics are readable", bool(list(engine.stream_logs(env, None))) and engine.get_metrics(env).ram_used_mb >= 0)
            engine.stop(env)
            step("stop", not engine.inspect(env).running)
            engine.resume(env)
            time.sleep(2)
            step("resume", engine.inspect(env).running)
        finally:
            engine.delete(env)
            Domain.objects.filter(environment=env).delete()
            project.delete() if hasattr(project, "delete") else None
            Workspace.objects.filter(pk=ws.pk).delete()
            user.delete()
            shutil.rmtree(work, ignore_errors=True)
        self.stdout.write("")
        if not all(steps):
            raise CommandError("Some steps failed.")
        self.stdout.write(self.style.SUCCESS("The Docker engine works on this machine."))

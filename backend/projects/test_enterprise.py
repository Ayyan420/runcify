import subprocess
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from infrastructure import enterprise
from infrastructure.models import EnterpriseSource
from projects.models import Project
from workspaces.models import Workspace


class EnterpriseTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user("o@example.com", "password12345")
        self.other = U.objects.create_user("x@example.com", "password12345")
        self.ws = Workspace.objects.create(name="W", owner=self.owner)
        self.p = Project.objects.create(workspace=self.ws, name="odoo-ee", stack="odoo", stack_version="18", edition="enterprise")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)

    def src(self, **kw):
        s = EnterpriseSource.get()
        for k, v in kw.items():
            setattr(s, k, v)
        s.save()

    def test_no_source_means_none(self):
        self.assertIsNone(enterprise.source_for(self.p))
        self.assertEqual(enterprise.availability(), {"platform": False, "own_allowed": True})

    def test_platform_source_uses_the_version_branch(self):
        self.src(mode="platform", repo="acme/odoo-ee", token="tok")
        self.assertEqual(enterprise.source_for(self.p), {"repo": "acme/odoo-ee", "token": "tok", "branch": "18.0", "own": False})

    def test_own_repo_wins_only_when_allowed(self):
        self.p.enterprise_repo, self.p.enterprise_token = "me/ee", "mine"
        self.src(mode="platform", repo="acme/odoo-ee", token="tok")
        self.assertFalse(enterprise.source_for(self.p)["own"])
        self.src(mode="both")
        got = enterprise.source_for(self.p)
        self.assertEqual((got["repo"], got["token"], got["own"], got["branch"]), ("me/ee", "mine", True, "18.0"))

    def test_token_is_encrypted_at_rest(self):
        self.src(mode="platform", repo="a/b", token="supersecret")
        from django.db import connection
        with connection.cursor() as c:
            c.execute("select token from infrastructure_enterprisesource")
            self.assertNotIn("supersecret", c.fetchone()[0])

    def test_branch_check_explains_each_failure(self):
        def resp(code):
            return Mock(status_code=code)
        with patch("infrastructure.enterprise._get", side_effect=[resp(404)]):
            self.assertIn("no such branch", enterprise.check_branch("a/b", "t", "18.0")[1])
        with patch("infrastructure.enterprise._get", side_effect=[resp(401)]):
            self.assertIn("token was refused", enterprise.check_branch("a/b", "t", "18.0")[1])
        with patch("infrastructure.enterprise._get", side_effect=[resp(200), resp(404)]):
            self.assertIn("web_enterprise", enterprise.check_branch("a/b", "t", "18.0")[1])
        with patch("infrastructure.enterprise._get", side_effect=[resp(200), resp(200)]):
            self.assertEqual(enterprise.check_branch("a/b", "t", "18.0"), (True, "ok"))
        self.assertFalse(enterprise.check_branch("bad name", "t", "18.0")[0])

    def test_settings_api_owner_only_and_never_returns_the_token(self):
        self.src(mode="both")
        r = self.api.patch(f"/api/projects/{self.p.id}/enterprise/", {"enterprise_repo": "me/ee", "enterprise_token": "mytoken"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["has_token"])
        self.assertNotIn("mytoken", r.content.decode())
        self.assertEqual(self.api.get(f"/api/projects/{self.p.id}/enterprise/").json()["repo"], "me/ee")
        stranger = APIClient()
        stranger.force_authenticate(self.other)
        self.assertEqual(stranger.get(f"/api/projects/{self.p.id}/enterprise/").status_code, 404)
        self.assertEqual(self.api.patch(f"/api/projects/{self.p.id}/enterprise/", {"enterprise_repo": "no spaces"}, format="json").status_code, 400)

    def test_own_repo_refused_when_platform_does_not_allow_it(self):
        self.src(mode="platform", repo="a/b", token="t")
        r = self.api.patch(f"/api/projects/{self.p.id}/enterprise/", {"enterprise_repo": "me/ee", "enterprise_token": "x"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_community_project_has_no_enterprise_settings(self):
        c = Project.objects.create(workspace=self.ws, name="plain", stack="odoo", stack_version="18")
        self.src(mode="both")
        self.assertEqual(self.api.patch(f"/api/projects/{c.id}/enterprise/", {"enterprise_repo": "me/ee"}, format="json").status_code, 400)


class BuildLayerTests(TestCase):
    def test_fetch_checks_marker_and_hides_token(self):
        from deployment_engine.docker_engine import DockerEngine, DockerEngineError
        U = get_user_model()
        ws = Workspace.objects.create(name="W2", owner=U.objects.create_user("w2@example.com", "password12345"))
        p = Project.objects.create(workspace=ws, name="e", stack="odoo", stack_version="17", edition="enterprise")
        EnterpriseSource.objects.update_or_create(pk=1, defaults={"mode": "platform", "repo": "acme/ee", "token": "SECRETTOKEN"})
        env = Mock(project=p)
        eng = DockerEngine.__new__(DockerEngine)
        eng.git_base_url = "https://github.com"
        eng._say = lambda *a, **k: None
        eng._text = lambda b: b.decode() if isinstance(b, bytes) else str(b)
        bad = subprocess.CompletedProcess([], 128, b"", b"fatal: auth failed SECRETTOKEN")
        with patch("deployment_engine.docker_engine.subprocess.run", return_value=bad):
            with self.assertRaises(DockerEngineError) as cm:
                eng._fetch_enterprise(env, Path(tempfile.mkdtemp()) / "x")
        self.assertNotIn("SECRETTOKEN", str(cm.exception))
        ok = subprocess.CompletedProcess([], 0, b"", b"")
        with patch("deployment_engine.docker_engine.subprocess.run", return_value=ok):
            with self.assertRaisesMessage(DockerEngineError, "web_enterprise"):
                eng._fetch_enterprise(env, Path(tempfile.mkdtemp()) / "y")

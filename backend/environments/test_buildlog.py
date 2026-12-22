from django.core.cache import cache
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from billing.tests import _ProjectFixtureTestCase
from environments import buildlog


class BuildLogUnitTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_lines_are_appended_read_from_an_offset_and_finished(self):
        buildlog.reset("e1")
        buildlog.append("e1", "step one\nstep two")
        first = buildlog.read("e1", 0)
        self.assertEqual((first["lines"], first["next_offset"], first["active"]), (["step one", "step two"], 2, True))
        buildlog.append("e1", "step three")
        self.assertEqual(buildlog.read("e1", 2)["lines"], ["step three"])
        buildlog.finish("e1", True)
        self.assertEqual((buildlog.read("e1", 3)["done"], buildlog.read("e1", 3)["ok"]), (True, True))

    def test_secrets_are_masked(self):
        buildlog.reset("e2")
        buildlog.append("e2", "export API_KEY=abc123 PASSWORD: hunter2\nAuthorization: Bearer xyz")
        text = " ".join(buildlog.read("e2")["lines"])
        for leaked in ("abc123", "hunter2"):
            self.assertNotIn(leaked, text)

    def test_log_is_capped(self):
        buildlog.reset("e3")
        buildlog.append("e3", "\n".join(f"l{i}" for i in range(buildlog.MAX_LINES + 50)))
        self.assertEqual(len(buildlog.read("e3")["lines"]), buildlog.MAX_LINES)

    def test_unknown_environment_reads_as_inactive(self):
        self.assertFalse(buildlog.read("nope")["active"])


class BuildLogApiTests(_ProjectFixtureTestCase):
    def test_owner_reads_and_strangers_get_404(self):
        from django.contrib.auth import get_user_model

        env = self.project.environments.get(kind="production")
        buildlog.reset(env.id)
        buildlog.append(env.id, "hello")
        res = self.client.get(f"/api/environments/{env.id}/build-log/?offset=0")
        self.assertEqual((res.status_code, res.json()["lines"]), (200, ["hello"]))
        other = APIClient()
        other.force_authenticate(get_user_model().objects.create_user("q@example.com", "password12345"))
        self.assertEqual(other.get(f"/api/environments/{env.id}/build-log/").status_code, 404)

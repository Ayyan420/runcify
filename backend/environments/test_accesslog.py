import json
import os
import tempfile
from datetime import timedelta

from django.utils import timezone

from billing.tests import _ProjectFixtureTestCase
from environments.accesslog import ingest, normalise_path, slow_routes, traffic_now
from environments.models import Domain, RequestStat, RouteStat


def _line(host, path, status=200, ms=50, when=None):
    when = when or timezone.now()
    return json.dumps({"RequestHost": host, "RequestPath": path, "DownstreamStatus": status, "Duration": ms * 1_000_000, "StartUTC": when.isoformat()}) + "\n"


class AccessLogTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        self.env = self.project.environments.get(kind="production")
        Domain.objects.filter(environment=self.env).update(hostname="shop.example.com")
        self.file = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False)
        self.addCleanup(lambda: os.path.exists(self.file.name) and os.unlink(self.file.name))

    def _write(self, *lines, close=True):
        self.file.write("".join(lines))
        self.file.flush()
        return self.file.name

    def test_normalise_folds_ids_and_drops_query(self):
        self.assertEqual(normalise_path("/users/42/orders?page=2"), "/users/:id/orders")
        self.assertEqual(normalise_path("/a/3f2b8c1e-aaaa-bbbb-cccc-1234567890ab"), "/a/:id")
        self.assertEqual(normalise_path(""), "/")

    def test_counts_requests_errors_and_time(self):
        path = self._write(_line("shop.example.com", "/", 200, 100), _line("shop.example.com", "/", 500, 300), _line("other.example.com", "/", 200, 5))
        self.assertEqual(ingest(path), 2)  # unknown host ignored
        stat = traffic_now(self.env)
        self.assertEqual(stat["error_rate"], 50.0)
        self.assertEqual(stat["avg_ms"], 200.0)
        self.assertEqual(stat["rpm"], 0.4)

    def test_only_reads_new_lines_and_skips_half_written_one(self):
        path = self._write(_line("shop.example.com", "/a"))
        ingest(path)
        self.file.write('{"RequestHost": "shop.exa')  # still being written
        self.file.flush()
        self.assertEqual(ingest(path), 0)
        self.file.write('mple.com", "RequestPath": "/b", "DownstreamStatus": 200, "Duration": 1000000, "StartUTC": "%s"}\n' % timezone.now().isoformat())
        self.file.flush()
        self.assertEqual(ingest(path), 1)
        self.assertEqual(sum(RequestStat.objects.values_list("requests", flat=True)), 2)

    def test_rotated_file_is_read_from_the_start(self):
        path = self._write(_line("shop.example.com", "/a"), _line("shop.example.com", "/a"))
        ingest(path)
        os.unlink(path)
        with open(path, "w") as fh:
            fh.write(_line("shop.example.com", "/z"))
        self.assertEqual(ingest(path), 1)

    def test_garbage_lines_and_missing_file_are_harmless(self):
        path = self._write("not json\n", "\n", _line("shop.example.com", "/ok"))
        self.assertEqual(ingest(path), 1)
        self.assertEqual(ingest("/no/such/file.log"), 0)

    def test_slow_routes_are_ranked_and_need_a_few_hits(self):
        lines = [_line("shop.example.com", "/slow", ms=900)] * 3 + [_line("shop.example.com", "/fast", ms=10)] * 5 + [_line("shop.example.com", "/once", ms=5000)]
        ingest(self._write(*lines))
        rows = slow_routes(self.env, 1)
        self.assertEqual([r[0] for r in rows], ["/slow", "/fast"])
        self.assertEqual(rows[0][1:], (900.0, 3))
        self.assertTrue(RouteStat.objects.filter(path="/once").exists())

    def test_old_traffic_is_not_in_the_current_rate(self):
        ingest(self._write(_line("shop.example.com", "/", when=timezone.now() - timedelta(minutes=30))))
        self.assertEqual(traffic_now(self.env)["rpm"], 0.0)

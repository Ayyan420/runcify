import gzip

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from django.contrib.auth import get_user_model
from environments.models import Environment
from projects.models import Project
from workspaces.models import Workspace


User = get_user_model()


class ChunkUploadTests(APITestCase):
    def setUp(self):
        import tempfile

        self.tmp = tempfile.mkdtemp()
        self.owner = User.objects.create_user("own@example.com", "password12345")
        ws = Workspace.objects.create(name="W", owner=self.owner)
        self.project = Project.objects.create(workspace=ws, name="shop")
        self.env = Environment.objects.create(project=self.project, kind="production", branch="main")
        self.client.force_authenticate(self.owner)
        self.base = f"/api/environments/{self.env.id}/backups/upload/"
        cache.clear()

    def _sql(self):
        return gzip.compress(("CREATE TABLE t (id int);\n" + "INSERT INTO t VALUES (1);\n" * 200000).encode())

    def test_upload_in_pieces_and_resume(self):
        from environments import db_inspection

        with override_settings(MEDIA_ROOT=self.tmp):
            db_inspection.TEMP_IMPORT_DIR = __import__("pathlib").Path(self.tmp) / "temp_imports"
            data = self._sql()
            start = self.client.post(self.base, {"filename": "dump.sql.gz", "size": len(data)}, format="json")
            self.assertEqual(start.status_code, 201)
            uid, size = start.data["upload_id"], start.data["chunk_size"]
            pieces = [data[i:i + size] for i in range(0, len(data), size)]
            self.assertGreaterEqual(len(pieces), 1)
            # a wrong-sized piece is refused
            bad = self.client.put(f"{self.base}{uid}/?index=0", b"x", content_type="application/octet-stream")
            if len(pieces) > 1 or len(pieces[0]) != 1:
                self.assertEqual(bad.status_code, 400)
            # finishing early lists what is missing
            if len(pieces) > 1:
                early = self.client.post(f"{self.base}{uid}/finish/")
                self.assertEqual(early.status_code, 400)
            for i, piece in enumerate(pieces):
                r = self.client.put(f"{self.base}{uid}/?index={i}", piece, content_type="application/octet-stream")
                self.assertEqual(r.status_code, 200, r.data)
            status = self.client.get(f"{self.base}{uid}/")
            self.assertEqual(status.data["received"], list(range(len(pieces))))
            done = self.client.post(f"{self.base}{uid}/finish/")
            self.assertEqual(done.status_code, 200, done.data)
            self.assertTrue(done.data["import_token"])

    def test_other_user_cannot_use_upload(self):
        start = self.client.post(self.base, {"filename": "d.sql", "size": 10}, format="json")
        other = User.objects.create_user("o2@example.com", "password12345")
        self.client.force_authenticate(other)
        r = self.client.put(f"{self.base}{start.data['upload_id']}/?index=0", b"0123456789", content_type="application/octet-stream")
        self.assertIn(r.status_code, (403, 404))

    def test_rejects_bad_size(self):
        r = self.client.post(self.base, {"filename": "d.sql", "size": 0}, format="json")
        self.assertEqual(r.status_code, 400)


class BigGzipInspectionTests(APITestCase):
    def test_gzip_dump_larger_than_the_sample_is_accepted(self):
        import io
        import os

        from environments.db_inspection import inspect_database_file

        body = "--\n-- PostgreSQL database dump\n--\nCREATE TABLE public.t (id integer, v text);\nCOPY public.t (id, v) FROM stdin;\n"
        body += "".join(f"{i}\t{os.urandom(8).hex()}\n" for i in range(300000))
        raw = gzip.compress(body.encode(), 1)
        self.assertGreater(len(raw), 2 * 1024 * 1024)
        result = inspect_database_file(io.BytesIO(raw), "big.sql.gz")
        self.assertTrue(result["is_valid"], result.get("error"))

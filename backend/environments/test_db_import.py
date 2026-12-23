import gzip
import io
import json
import zipfile
from unittest.mock import patch, MagicMock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from core.otp import generate_otp
from environments.db_inspection import (
    delete_temp_import,
    get_temp_import,
    inspect_database_file,
    prepare_restore_payload,
    save_temp_import,
)
from environments.models import BackupRecord, Environment
from environments.views import IMPORT_TO_PRODUCTION_PURPOSE
from projects.models import Project
from workspaces.models import Workspace

User = get_user_model()


class DatabaseInspectionUnitTests(TestCase):
    def test_inspect_empty_file(self):
        buf = io.BytesIO(b"")
        res = inspect_database_file(buf, "empty.sql")
        self.assertFalse(res["is_valid"])
        self.assertEqual(res["detected_type"], "empty")

    def test_inspect_odoo_zip_with_filestore(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            dump_sql = (
                "CREATE TABLE ir_module_module (id serial, name varchar);\n"
                "CREATE TABLE res_users (id serial, login varchar);\n"
                "CREATE TABLE ir_model (id serial, model varchar);\n"
            )
            zf.writestr("dump.sql", dump_sql)
            zf.writestr("filestore/0a/0a12345", b"fake image attachment data")
        buf.seek(0)

        res = inspect_database_file(buf, "odoo_backup.zip")
        self.assertTrue(res["is_valid"])
        self.assertEqual(res["detected_type"], "odoo_zip")
        self.assertTrue(res["has_filestore"])
        self.assertEqual(res["filestore_file_count"], 1)
        self.assertTrue(res["is_odoo"])
        self.assertIn("res_users", res["sample_tables"])

    def test_inspect_postgres_custom_dump(self):
        pg_custom_bytes = b"PGDMP\x01\x0c\x00\x00somebinarypayload"
        buf = io.BytesIO(pg_custom_bytes)
        res = inspect_database_file(buf, "mydb.dump")
        self.assertTrue(res["is_valid"])
        self.assertEqual(res["detected_type"], "postgres_custom")
        self.assertEqual(res["database"], "postgres")

    def test_inspect_django_plain_sql(self):
        sql = (
            "-- PostgreSQL database dump\n"
            "SET client_encoding = 'UTF8';\n"
            "CREATE TABLE django_migrations (id serial, app varchar, name varchar);\n"
            "CREATE TABLE auth_user (id serial, username varchar);\n"
        )
        buf = io.BytesIO(sql.encode("utf-8"))
        res = inspect_database_file(buf, "backup.sql")
        self.assertTrue(res["is_valid"])
        self.assertEqual(res["detected_type"], "plain_sql")
        self.assertTrue(res["is_django"])
        self.assertIn("auth_user", res["sample_tables"])

    def test_inspect_gzipped_sql(self):
        sql = (
            "CREATE TABLE products (id serial, name varchar);\n"
            "INSERT INTO products VALUES (1, 'Widget');\n"
        )
        gz_buf = io.BytesIO()
        with gzip.GzipFile(fileobj=gz_buf, mode="wb") as gz:
            gz.write(sql.encode("utf-8"))
        gz_buf.seek(0)

        res = inspect_database_file(gz_buf, "backup.sql.gz")
        self.assertTrue(res["is_valid"])
        self.assertEqual(res["detected_type"], "plain_sql")
        self.assertIn("products", res["sample_tables"])

    def test_reject_unsafe_zip_slip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../../etc/passwd", "root:x:0:0:root:/root:/bin/bash")
            zf.writestr("dump.sql", "CREATE TABLE test (id int);")
        buf.seek(0)

        res = inspect_database_file(buf, "malicious.zip")
        self.assertFalse(res["is_valid"])
        self.assertIn("unsafe relative", res["error"])

    def test_reject_unrecognized_binary(self):
        buf = io.BytesIO(b"\x7fELF\x02\x01\x01\x00somelinuxbinary")
        res = inspect_database_file(buf, "binary.bin")
        self.assertFalse(res["is_valid"])
        self.assertEqual(res["detected_type"], "unknown")


class DatabaseImportAPITests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="test@example.com", password="password123")
        self.workspace = Workspace.objects.create(name="Acme Corp", owner=self.user)
        self.project = Project.objects.create(
            workspace=self.workspace,
            name="My Odoo App",
            stack="odoo",
            database="postgres",
        )
        self.prod_env = Environment.objects.create(
            project=self.project,
            branch="main",
            kind="production",
            status="running",
            container_ref="container_prod_123",
        )
        self.staging_env = Environment.objects.create(
            project=self.project,
            branch="staging",
            kind="staging",
            status="running",
            container_ref="container_stag_123",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _sample_odoo_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            dump_sql = "CREATE TABLE res_users (id serial, login varchar);\nCREATE TABLE ir_module_module (id serial);\n"
            zf.writestr("dump.sql", dump_sql)
            zf.writestr("filestore/sample.txt", b"attachment data")
        buf.seek(0)
        return buf.getvalue()

    def test_inspect_import_endpoint_success(self):
        content = self._sample_odoo_zip()
        uploaded_file = SimpleUploadedFile("odoo_dump.zip", content, content_type="application/zip")

        url = f"/api/environments/{self.staging_env.id}/backups/inspect-import/"
        resp = self.client.post(url, {"file": uploaded_file}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["valid"])
        self.assertIn("import_token", data)
        self.assertEqual(data["inspection"]["detected_type"], "odoo_zip")
        self.assertTrue(data["inspection"]["has_filestore"])

        # Check retrieval from temp store
        token = data["import_token"]
        path, meta = get_temp_import(token)
        self.assertTrue(path.exists())
        self.assertEqual(meta["detected_type"], "odoo_zip")

        delete_temp_import(token)
        self.assertIsNone(get_temp_import(token))

    def test_inspect_import_endpoint_rejects_invalid_file(self):
        bad_file = SimpleUploadedFile("random.txt", b"Hello, this is just plain english words with no sql at all.", content_type="text/plain")
        url = f"/api/environments/{self.staging_env.id}/backups/inspect-import/"
        resp = self.client.post(url, {"file": bad_file}, format="multipart")
        self.assertEqual(resp.status_code, 400)
        data = resp.json()
        self.assertEqual(data["error"]["code"], "invalid_database_file")

    @patch("environments.long_ops.get_engine")
    @patch("environments.long_ops.read_backup", new=lambda *a: b"dump")
    @patch("environments.long_ops.get_backup_storage", new=MagicMock())
    @patch("environments.views.get_backup_storage")
    def test_import_execute_to_staging_without_otp(self, mock_get_storage, mock_get_engine):
        mock_storage = MagicMock()
        mock_storage.save.return_value = ("storage/path/backup.dump", 1024)
        mock_get_storage.return_value = mock_storage

        mock_engine = MagicMock()
        mock_engine.neutralize.return_value = None
        mock_get_engine.return_value = mock_engine

        # First inspect
        content = self._sample_odoo_zip()
        uploaded_file = SimpleUploadedFile("odoo_dump.zip", content, content_type="application/zip")
        url_inspect = f"/api/environments/{self.staging_env.id}/backups/inspect-import/"
        resp_inspect = self.client.post(url_inspect, {"file": uploaded_file}, format="multipart")
        token = resp_inspect.json()["import_token"]

        # Execute into staging
        url_exec = f"/api/environments/{self.staging_env.id}/backups/import-execute/"
        resp_exec = self.client.post(
            url_exec,
            {"import_token": token, "target_environment_id": str(self.staging_env.id)},
            format="json",
        )
        self.assertEqual(resp_exec.status_code, 200)
        self.assertTrue(resp_exec.json()["imported"])
        self.assertTrue(mock_engine.restore_data.called)
        self.assertTrue(mock_engine.neutralize.called)

        # Permanent backup record was created
        backup_id = resp_exec.json()["backup_id"]
        self.assertTrue(BackupRecord.objects.filter(pk=backup_id).exists())

    @patch("environments.views.send_platform_email")
    def test_import_to_production_request_otp(self, mock_send_email):
        content = self._sample_odoo_zip()
        uploaded_file = SimpleUploadedFile("odoo_dump.zip", content, content_type="application/zip")
        resp_inspect = self.client.post(
            f"/api/environments/{self.prod_env.id}/backups/inspect-import/",
            {"file": uploaded_file, "target_environment_id": str(self.prod_env.id)},
            format="multipart",
        )
        token = resp_inspect.json()["import_token"]

        url_req = f"/api/environments/{self.prod_env.id}/backups/import-to-production/request/"
        resp_req = self.client.post(
            url_req,
            {"import_token": token, "target_environment_id": str(self.prod_env.id)},
            format="json",
        )
        self.assertEqual(resp_req.status_code, 200)
        self.assertTrue(resp_req.json()["sent"])
        self.assertEqual(resp_req.json()["sent_to"], self.user.email)
        self.assertTrue(mock_send_email.called)

    @patch("environments.long_ops.get_engine")
    @patch("environments.long_ops.read_backup", new=lambda *a: b"dump")
    @patch("environments.long_ops.get_backup_storage", new=MagicMock())
    @patch("environments.views.get_backup_storage")
    def test_import_execute_to_production_requires_otp(self, mock_get_storage, mock_get_engine):
        mock_storage = MagicMock()
        mock_storage.save.return_value = ("storage/path/prod.dump", 2048)
        mock_get_storage.return_value = mock_storage

        mock_engine = MagicMock()
        mock_engine.neutralize.return_value = None
        mock_get_engine.return_value = mock_engine

        # Inspect
        content = self._sample_odoo_zip()
        uploaded_file = SimpleUploadedFile("odoo_dump.zip", content, content_type="application/zip")
        resp_inspect = self.client.post(
            f"/api/environments/{self.prod_env.id}/backups/inspect-import/",
            {"file": uploaded_file, "target_environment_id": str(self.prod_env.id)},
            format="multipart",
        )
        token = resp_inspect.json()["import_token"]

        # Attempt execute without code
        url_exec = f"/api/environments/{self.prod_env.id}/backups/import-execute/"
        resp_fail = self.client.post(
            url_exec,
            {"import_token": token, "target_environment_id": str(self.prod_env.id), "code": ""},
            format="json",
        )
        self.assertEqual(resp_fail.status_code, 400)
        self.assertEqual(resp_fail.json()["error"]["code"], "invalid_code")

        # Attempt with wrong code
        resp_fail2 = self.client.post(
            url_exec,
            {"import_token": token, "target_environment_id": str(self.prod_env.id), "code": "000000"},
            format="json",
        )
        self.assertEqual(resp_fail2.status_code, 400)

        # Generate real valid code
        identifier = f"{token}:{self.prod_env.id}"
        valid_code = generate_otp(IMPORT_TO_PRODUCTION_PURPOSE, identifier)

        # Execute with valid code
        resp_ok = self.client.post(
            url_exec,
            {"import_token": token, "target_environment_id": str(self.prod_env.id), "code": valid_code},
            format="json",
        )
        self.assertEqual(resp_ok.status_code, 200)
        self.assertTrue(resp_ok.json()["imported"])
        self.assertTrue(mock_engine.restore_data.called)
        # Neutralize is NOT called for production
        self.assertFalse(mock_engine.neutralize.called)

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from environments.models import BackupAccessRequest, BackupGrant, BackupRecord, Environment
from projects.models import Project, ProjectMember
from workspaces.models import Workspace


class BackupAccessTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user("owner@example.com", "password12345")
        self.dev = U.objects.create_user("dev@example.com", "password12345")
        self.stranger = U.objects.create_user("x@example.com", "password12345")
        ws = Workspace.objects.create(name="W", owner=self.owner)
        self.project = Project.objects.create(workspace=ws, name="shop")
        ProjectMember.objects.create(project=self.project, user=self.owner, role="owner")
        ProjectMember.objects.create(project=self.project, user=self.dev, role="admin")
        self.env = Environment.objects.create(project=self.project, kind="production", branch="main")
        self.b1 = BackupRecord.objects.create(environment=self.env, kind="manual", storage_key="k1")
        self.b2 = BackupRecord.objects.create(environment=self.env, kind="manual", storage_key="k2")

    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def hide(self):
        Project.objects.filter(pk=self.project.pk).update(backups_open=False)

    def ids(self, user):
        r = self.api(user).get(f"/api/environments/{self.env.id}/backups/")
        self.assertEqual(r.status_code, 200)
        return {x["id"] for x in r.json()["results"]}

    def test_open_by_default_nothing_changes(self):
        self.assertEqual(self.ids(self.dev), {str(self.b1.id), str(self.b2.id)})

    def test_hidden_hides_from_everyone_even_owner(self):
        self.hide()
        self.assertEqual(self.ids(self.owner), set())
        self.assertEqual(self.ids(self.dev), set())

    def test_hidden_blocks_create_download_restore_import(self):
        self.hide()
        c = self.api(self.owner)
        self.assertEqual(c.post(f"/api/environments/{self.env.id}/backups/", {}, format="json").status_code, 403)
        self.assertEqual(c.get(f"/api/environments/backups/{self.b1.id}/download/").status_code, 403)
        self.assertEqual(c.post(f"/api/environments/backups/{self.b1.id}/restore-to-staging/", {"target_environment_id": str(self.env.id)}, format="json").status_code, 403)
        self.assertEqual(c.post(f"/api/environments/backups/{self.b1.id}/restore-to-production/request/", {"target_environment_id": str(self.env.id)}, format="json").status_code, 403)
        self.assertEqual(c.post(f"/api/environments/{self.env.id}/backups/import-to-production/request/", {}, format="json").status_code, 403)

    def test_one_backup_grant_shows_and_downloads_only_that_one(self):
        self.hide()
        BackupGrant.objects.create(project=self.project, user=self.dev, backup=self.b1)
        self.assertEqual(self.ids(self.dev), {str(self.b1.id)})
        self.assertNotEqual(self.api(self.dev).get(f"/api/environments/backups/{self.b1.id}/download/").status_code, 403)
        self.assertEqual(self.api(self.dev).get(f"/api/environments/backups/{self.b2.id}/download/").status_code, 403)
        self.assertEqual(self.api(self.dev).post(f"/api/environments/backups/{self.b1.id}/restore-to-staging/", {"target_environment_id": str(self.env.id)}, format="json").status_code, 403)

    def test_all_grant_opens_everything_for_that_person_only(self):
        self.hide()
        BackupGrant.objects.create(project=self.project, user=self.dev)
        self.assertEqual(len(self.ids(self.dev)), 2)
        self.assertEqual(self.ids(self.owner), set())

    def test_expired_and_revoked_grants_do_not_count(self):
        self.hide()
        BackupGrant.objects.create(project=self.project, user=self.dev, expires_at=timezone.now() - timedelta(minutes=1))
        BackupGrant.objects.create(project=self.project, user=self.dev, revoked=True)
        self.assertEqual(self.ids(self.dev), set())

    def test_request_flow(self):
        self.hide()
        c = self.api(self.dev)
        url = f"/api/environments/backup-access/{self.project.id}/"
        self.assertEqual(c.get(url).json()["level"], "none")
        self.assertEqual(c.post(url, {"message": "short"}, format="json").status_code, 400)
        with patch("branding.alerts.alert_operator") as alert:
            self.assertEqual(c.post(url, {"message": "I need last week's data back"}, format="json").status_code, 201)
            self.assertTrue(alert.called)
        self.assertEqual(c.post(url, {"message": "I need last week's data back"}, format="json").status_code, 409)
        self.assertEqual(len(c.get(url).json()["requests"]), 1)

    def test_request_when_open_is_refused(self):
        r = self.api(self.dev).post(f"/api/environments/backup-access/{self.project.id}/", {"message": "please open the backups"}, format="json")
        self.assertEqual(r.status_code, 409)

    def test_stranger_cannot_see_or_request(self):
        c = self.api(self.stranger)
        url = f"/api/environments/backup-access/{self.project.id}/"
        self.assertEqual(c.get(url).status_code, 404)
        self.assertEqual(c.post(url, {"message": "let me in please"}, format="json").status_code, 404)
        self.assertFalse(BackupAccessRequest.objects.exists())

    def test_staff_always_see_hidden_backups(self):
        self.hide()
        staff = get_user_model().objects.create_user("s@example.com", "password12345", is_staff=True, is_superuser=True)
        self.assertEqual(len(self.ids(staff)), 2)

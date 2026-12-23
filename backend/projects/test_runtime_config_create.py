from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from projects.models import Project
from workspaces.models import Workspace


class RuntimeConfigCreateTests(APITestCase):
    def test_patch_creates_missing_config(self):
        owner = get_user_model().objects.create_user("rc@example.com", "password12345")
        project = Project.objects.create(workspace=Workspace.objects.create(name="W", owner=owner), name="app")
        project.runtime_config.delete() if hasattr(project, "runtime_config") else None
        self.client.force_authenticate(owner)
        from projects.models import ProjectRuntimeConfig
        ProjectRuntimeConfig.objects.filter(project=project).delete()
        r = self.client.patch(f"/api/projects/{project.id}/runtime-config/", {}, format="json")
        self.assertEqual(r.status_code, 200, getattr(r, "data", None))

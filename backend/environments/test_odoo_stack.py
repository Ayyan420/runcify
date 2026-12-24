from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from billing.models import Plan
from branding.models import StackConfig
from environments.odoo_config import DEFAULT_ODOO_VERSION, detect_stack_from_repo, normalize_odoo_version
from projects.models import Project
from workspaces.models import Workspace

User = get_user_model()


class OdooVersionAndStackDetectionTest(TestCase):
    def test_normalize_odoo_version(self):
        # Odoo 17 variations
        self.assertEqual(normalize_odoo_version("17"), "17")
        self.assertEqual(normalize_odoo_version("17.0"), "17")
        self.assertEqual(normalize_odoo_version("odoo17"), "17")
        self.assertEqual(normalize_odoo_version("odoo-17"), "17")
        self.assertEqual(normalize_odoo_version("odoo_17"), "17")
        self.assertEqual(normalize_odoo_version("odoo 17"), "17")

        # Odoo 18 variations
        self.assertEqual(normalize_odoo_version("18"), "18")
        self.assertEqual(normalize_odoo_version("18.0"), "18")
        self.assertEqual(normalize_odoo_version("odoo18"), "18")
        self.assertEqual(normalize_odoo_version("odoo-18"), "18")

        # Odoo 19 variations
        self.assertEqual(normalize_odoo_version("19"), "19")
        self.assertEqual(normalize_odoo_version("19.0"), "19")
        self.assertEqual(normalize_odoo_version("odoo19"), "19")
        self.assertEqual(normalize_odoo_version("odoo-19"), "19")

        # Odoo 20 variations
        self.assertEqual(normalize_odoo_version("20"), "20")
        self.assertEqual(normalize_odoo_version("20.0"), "20")
        self.assertEqual(normalize_odoo_version("odoo20"), "20")
        self.assertEqual(normalize_odoo_version("odoo-20"), "20")

        # Edge cases and defaults
        self.assertEqual(normalize_odoo_version(""), DEFAULT_ODOO_VERSION)
        self.assertEqual(normalize_odoo_version(None), DEFAULT_ODOO_VERSION)
        self.assertEqual(normalize_odoo_version("unknown"), DEFAULT_ODOO_VERSION)

    def test_detect_stack_from_repo_heuristics(self):
        # From repo names
        res17 = detect_stack_from_repo(repo_name="acme-odoo17-custom")
        self.assertTrue(res17["detected"])
        self.assertEqual(res17["stack"], "odoo")
        self.assertEqual(res17["version"], "17")

        res18 = detect_stack_from_repo(repo_name="enterprise-odoo18")
        self.assertTrue(res18["detected"])
        self.assertEqual(res18["stack"], "odoo")
        self.assertEqual(res18["version"], "18")

        res19 = detect_stack_from_repo(repo_name="my-odoo19-portal")
        self.assertTrue(res19["detected"])
        self.assertEqual(res19["stack"], "odoo")
        self.assertEqual(res19["version"], "19")

        res20 = detect_stack_from_repo(repo_name="runcify-odoo20-addons")
        self.assertTrue(res20["detected"])
        self.assertEqual(res20["stack"], "odoo")
        self.assertEqual(res20["version"], "20")

        # From branches
        res_branch = detect_stack_from_repo(repo_name="my-app", branch="18.0")
        self.assertTrue(res_branch["detected"])
        self.assertEqual(res_branch["stack"], "odoo")
        self.assertEqual(res_branch["version"], "18")

        res_branch20 = detect_stack_from_repo(repo_name="my-custom-modules", branch="20.0")
        self.assertTrue(res_branch20["detected"])
        self.assertEqual(res_branch20["stack"], "odoo")
        self.assertEqual(res_branch20["version"], "20")

    def test_detect_stack_from_manifest(self):
        manifest_text = "{'name': 'Custom Module', 'version': '19.0.1.0.0', 'depends': ['base']}"
        res = detect_stack_from_repo(
            repo_name="addons",
            file_list=["__manifest__.py"],
            manifest_content=manifest_text,
        )
        self.assertTrue(res["detected"])
        self.assertEqual(res["stack"], "odoo")
        self.assertEqual(res["version"], "19")

    def test_detect_stack_api_endpoint(self):
        from accounts.models import User

        client = APIClient()
        client.force_authenticate(User(email="x@x.test"))
        response = client.post(
            "/api/github/detect-stack/",
            {"repo_full_name": "company/odoo20-pos", "branch": "20.0"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["detected"])
        self.assertEqual(data["stack"], "odoo")
        self.assertEqual(data["version"], "20")

    def test_stack_catalog_contains_odoo_versions(self):
        client = APIClient()
        response = client.get("/api/branding/stacks/")
        self.assertEqual(response.status_code, 200)
        data = response.json()["results"]
        odoo_stack = next((s for s in data if s["stack"] == "odoo"), None)
        self.assertIsNotNone(odoo_stack)
        self.assertIn("17", odoo_stack["versions"])
        self.assertIn("18", odoo_stack["versions"])
        self.assertIn("19", odoo_stack["versions"])
        self.assertIn("20", odoo_stack["versions"])

    def test_project_create_normalizes_odoo_version(self):
        user = User.objects.create_user(email="odootest@example.com", password="password123")
        workspace = Workspace.objects.create(name="Odoo WS", owner=user)
        plan = Plan.objects.create(
            name="Odoo Dedicated",
            stack="odoo",
            production_cpu=2,
            production_ram_mb=4096,
            staging_cpu=1,
            staging_ram_mb=2048,
            storage_gb=50,
            price_monthly_cents=5000,
            price_annual_cents=50000,
            is_active=True,
        )
        from infrastructure.models import Server
        Server.objects.create(
            name="test-server", provider="other", region="local", hostname_or_ip="127.0.0.1",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=200, deployment_engine_ref="test-server",
        )
        client = APIClient()
        client.force_authenticate(user=user)

        # Test creating with "odoo20" as stack_version
        payload = {
            "name": "Odoo 20 Project",
            "stack": "odoo",
            "stack_version": "odoo20",
            "plan_id": str(plan.id),
            "billing_period": "monthly",
            "start_trial": True,
            "installation_id": "manual-123",
            "repo_full_name": "user/odoo20-addons",
            "default_branch": "20.0",
        }
        res = client.post("/api/projects/", payload, format="json")
        self.assertEqual(res.status_code, 201, res.json())
        project = Project.objects.get(id=res.json()["id"])
        self.assertEqual(project.stack_version, "20")
        self.assertEqual(project.database, "postgres")

    def test_multistack_and_runtime_matrix_detection(self):
        # Test Odoo 18 runtime details
        res_odoo18 = detect_stack_from_repo(repo_name="my-odoo18-crm", branch="18.0")
        self.assertEqual(res_odoo18["stack"], "odoo")
        self.assertEqual(res_odoo18["version"], "18")
        self.assertEqual(res_odoo18["detected_database"], "postgres")
        self.assertEqual(res_odoo18["python_version"], "3.12")
        self.assertIn("PostgreSQL", res_odoo18["postgres_version"])

        # Test Odoo 20 runtime details
        res_odoo20 = detect_stack_from_repo(repo_name="my-odoo20-pos", branch="20.0")
        self.assertEqual(res_odoo20["stack"], "odoo")
        self.assertEqual(res_odoo20["version"], "20")
        self.assertEqual(res_odoo20["detected_database"], "postgres")
        self.assertIn("3.13", res_odoo20["python_version"])

        # Test Django detection with requirements
        res_django = detect_stack_from_repo(
            repo_name="my-saas-api",
            file_list=["manage.py", "requirements.txt"],
            requirements_content="Django==5.2\npsycopg2-binary==2.9.9\ncelery==5.3.6\n",
        )
        self.assertEqual(res_django["stack"], "python_django")
        self.assertEqual(res_django["detected_database"], "postgres")
        self.assertEqual(res_django["python_version"], "3.12")

        # Test Node.js detection with package.json
        res_node = detect_stack_from_repo(
            repo_name="frontend-app",
            file_list=["package.json"],
            package_json_content='{"name": "app", "engines": {"node": ">=20"}, "dependencies": {"pg": "^8.0.0"}}',
        )
        self.assertEqual(res_node["stack"], "node")
        self.assertEqual(res_node["version"], "20")
        self.assertEqual(res_node["detected_database"], "postgres")

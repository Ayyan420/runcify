import ast
import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class RegisteredTaskTests(SimpleTestCase):
    def test_a_fresh_worker_knows_every_task(self):
        """In this process everything is imported already, which hides the mistake. A worker starts clean, so ask a clean process."""
        base, wanted = Path(settings.BASE_DIR), {}
        for path in base.glob("*/*.py"):
            if path.name.startswith("test"):
                continue
            module = f"{path.parent.name}.{path.stem}"
            for node in ast.walk(ast.parse(path.read_text())):
                if not isinstance(node, ast.FunctionDef):
                    continue
                for deco in node.decorator_list:
                    call = deco.func if isinstance(deco, ast.Call) else deco
                    if getattr(call, "id", "") == "shared_task":
                        names = [k.value.value for k in getattr(deco, "keywords", []) if k.arg == "name"]
                        wanted[names[0] if names else f"{module}.{node.name}"] = module
        self.assertGreater(len(wanted), 20)
        code = "from runcify.celery import app; app.loader.import_default_modules(); print('\\n'.join(app.tasks))"
        out = subprocess.run([sys.executable, "-c", code], cwd=base, env={**os.environ, "DEPLOYMENT_ENGINE": "fake"}, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-800:])
        self.assertEqual({n: m for n, m in wanted.items() if n not in out.stdout.split()}, {})

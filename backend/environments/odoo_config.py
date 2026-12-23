"""
Odoo & Multi-stack version definitions, runtime compatibility matrix, and auto-detection.
Supports Odoo 17, 18, 19, and 20, as well as Django, FastAPI, Flask, Node.js, and Dockerfile.
"""

import re
from typing import Any, Dict, List, Optional

SUPPORTED_ODOO_VERSIONS = ["17", "18", "19", "20"]
DEFAULT_ODOO_VERSION = "17"

# Official runtime compatibility matrix for Odoo releases
ODOO_RUNTIME_MATRIX: Dict[str, Dict[str, str]] = {
    "17": {
        "python_version": "3.10 / 3.11",
        "postgres_version": "13 - 16 (PostgreSQL 16 recommended)",
        "database": "postgres",
        "docker_image": "odoo:17.0",
        "notes": "Official Odoo 17 Community base container bundles Python 3.11 and connects to PostgreSQL 16.",
    },
    "18": {
        "python_version": "3.12",
        "postgres_version": "15 - 16 (PostgreSQL 16 recommended)",
        "database": "postgres",
        "docker_image": "odoo:18.0",
        "notes": "Official Odoo 18 Community base container bundles Python 3.12 and connects to PostgreSQL 16.",
    },
    "19": {
        "python_version": "3.12 / 3.13",
        "postgres_version": "16 - 17 (PostgreSQL 16/17 recommended)",
        "database": "postgres",
        "docker_image": "odoo:19.0",
        "notes": "Official Odoo 19 Community base container bundles Python 3.12/3.13 and connects to PostgreSQL 16/17.",
    },
    "20": {
        "python_version": "3.13 / 3.14",
        "postgres_version": "16 - 17 (PostgreSQL 17 recommended)",
        "database": "postgres",
        "docker_image": "odoo:20.0",
        "notes": "Official Odoo 20 Community base container bundles Python 3.13+ and connects to PostgreSQL 17.",
    },
}


def normalize_odoo_version(raw_version: Optional[str]) -> str:
    """
    Normalizes any Odoo version input into canonical major version ('17', '18', '19', '20').
    Handles variations like 'odoo17', 'odoo-18', '19.0', '20.0', 'odoo 20', etc.
    Defaults to '17' if unspecified or unrecognized.
    """
    if not raw_version:
        return DEFAULT_ODOO_VERSION

    cleaned = str(raw_version).strip().lower()
    if not cleaned:
        return DEFAULT_ODOO_VERSION

    # Check for supported versions in descending order to prevent 1 matching 17/18/19
    for v in ["20", "19", "18", "17"]:
        if re.search(rf"(?:^|[^\d])(?:odoo[-_\s]?)?{v}(?:\.0)?(?:[^\d]|$)", cleaned):
            return v

    # Direct digit extraction if formatted like '17.0.1.0'
    m = re.search(r"\b(17|18|19|20)\b", cleaned)
    if m:
        return m.group(1)

    return DEFAULT_ODOO_VERSION


def detect_stack_from_repo(
    repo_name: str = "",
    branch: str = "",
    file_list: Optional[List[str]] = None,
    manifest_content: Optional[str] = None,
    runtime_content: Optional[str] = None,
    requirements_content: Optional[str] = None,
    package_json_content: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Auto-detects application stack, version, runtime Python/Node version, and required database
    from repository metadata, file lists, or manifest files.
    Specifically prioritizes accurate detection of Odoo 17, 18, 19, and 20.
    """
    file_list = file_list or []
    files_lower = [f.lower().strip() for f in file_list]
    repo_lower = repo_name.lower().strip()
    branch_lower = branch.lower().strip()
    combined_name = f"{repo_lower} {branch_lower}"

    # Helper to detect database from requirements or package.json
    def _detect_db_from_requirements(req: str) -> str:
        req_l = req.lower()
        if any(p in req_l for p in ["psycopg2", "psycopg", "asyncpg", "postgresql"]):
            return "postgres"
        if any(m in req_l for m in ["mysqlclient", "pymysql", "mysql-connector"]):
            return "mysql"
        if any(m in req_l for m in ["pymongo", "motor"]):
            return "mongodb"
        if any(r in req_l for r in ["redis", "valkey", "django-redis"]):
            return "valkey"
        return "postgres"  # default for python web apps

    def _detect_db_from_package_json(pkg: str) -> str:
        pkg_l = pkg.lower()
        if any(p in pkg_l for p in ["pg", "pg-promise", "postgres"]):
            return "postgres"
        if any(m in pkg_l for m in ["mysql2", "mysql"]):
            return "mysql"
        if any(d in pkg_l for d in ["mongodb", "mongoose"]):
            return "mongodb"
        if any(r in pkg_l for r in ["ioredis", "redis"]):
            return "valkey"
        return "none"

    # 1. Manifest / file-based detection for Odoo (highest confidence)
    has_odoo_manifest = any(
        f.endswith("__manifest__.py")
        or f.endswith("__openerp__.py")
        or f.endswith("odoo.conf")
        or "/addons/" in f
        or f.startswith("addons/")
        for f in files_lower
    )

    if has_odoo_manifest or manifest_content:
        odoo_version = DEFAULT_ODOO_VERSION
        if manifest_content:
            m = re.search(r"['\"]version['\"]\s*:\s*['\"](\d+(?:\.\d+)?)", manifest_content, re.IGNORECASE)
            if m:
                odoo_version = normalize_odoo_version(m.group(1))
            else:
                odoo_version = normalize_odoo_version(combined_name)
        else:
            odoo_version = normalize_odoo_version(combined_name)

        matrix_info = ODOO_RUNTIME_MATRIX.get(odoo_version, ODOO_RUNTIME_MATRIX["17"])
        return {
            "detected": True,
            "stack": "odoo",
            "version": odoo_version,
            "detected_database": "postgres",
            "python_version": matrix_info["python_version"],
            "postgres_version": matrix_info["postgres_version"],
            "confidence": "high",
            "reason": f"Detected Odoo {odoo_version}.0 (Python {matrix_info['python_version']} · PostgreSQL 16/17)",
        }

    # 2. Package / framework files detection
    if any(f == "manage.py" or f.endswith("/manage.py") for f in files_lower):
        db = _detect_db_from_requirements(requirements_content or "") if requirements_content else "postgres"
        py_ver = "3.12"
        if runtime_content and "python-" in runtime_content:
            py_ver = runtime_content.replace("python-", "").strip()
        return {
            "detected": True,
            "stack": "python_django",
            "version": "5.2",
            "detected_database": db,
            "python_version": py_ver,
            "confidence": "high",
            "reason": f"Detected Django project (Python {py_ver} · Database {db})",
        }

    if any(f == "package.json" or f.endswith("/package.json") for f in files_lower):
        db = _detect_db_from_package_json(package_json_content or "") if package_json_content else "none"
        node_ver = "22"
        if package_json_content and '"node"' in package_json_content:
            m = re.search(r'"node":\s*"[^0-9]*(\d+)', package_json_content)
            if m and m.group(1) in ["18", "20", "22"]:
                node_ver = m.group(1)
        return {
            "detected": True,
            "stack": "node",
            "version": node_ver,
            "detected_database": db,
            "node_version": node_ver,
            "confidence": "high",
            "reason": f"Detected Node.js project (Node {node_ver} · Database {db})",
        }

    if any(f == "dockerfile" or f.endswith("/dockerfile") for f in files_lower):
        return {
            "detected": True,
            "stack": "dockerfile",
            "version": "",
            "detected_database": "none",
            "confidence": "high",
            "reason": "Detected custom Dockerfile build",
        }

    # 3. Name & branch heuristics (fast, offline, works during repo selection / typing)
    if "odoo" in repo_lower or "odoo" in branch_lower:
        odoo_version = normalize_odoo_version(combined_name)
        matrix_info = ODOO_RUNTIME_MATRIX.get(odoo_version, ODOO_RUNTIME_MATRIX["17"])
        return {
            "detected": True,
            "stack": "odoo",
            "version": odoo_version,
            "detected_database": "postgres",
            "python_version": matrix_info["python_version"],
            "postgres_version": matrix_info["postgres_version"],
            "confidence": "medium",
            "reason": f"Detected Odoo {odoo_version}.0 (Python {matrix_info['python_version']} · PostgreSQL 16)",
        }

    # Branch pattern like '17.0', '18.0', '19.0', '20.0'
    for v in ["20", "19", "18", "17"]:
        if branch_lower in [f"{v}.0", v, f"v{v}.0", f"release-{v}.0"]:
            matrix_info = ODOO_RUNTIME_MATRIX[v]
            return {
                "detected": True,
                "stack": "odoo",
                "version": v,
                "detected_database": "postgres",
                "python_version": matrix_info["python_version"],
                "postgres_version": matrix_info["postgres_version"],
                "confidence": "medium",
                "reason": f"Detected Odoo {v}.0 from branch name '{branch}'",
            }

    if "django" in repo_lower:
        return {
            "detected": True,
            "stack": "python_django",
            "version": "5.2",
            "detected_database": "postgres",
            "python_version": "3.12",
            "confidence": "medium",
            "reason": "Detected Django application (Python 3.12 · PostgreSQL)",
        }

    if "fastapi" in repo_lower:
        return {
            "detected": True,
            "stack": "python_fastapi",
            "version": "python-3.13",
            "detected_database": "postgres",
            "python_version": "3.13",
            "confidence": "medium",
            "reason": "Detected FastAPI application (Python 3.13 · PostgreSQL)",
        }

    if "flask" in repo_lower:
        return {
            "detected": True,
            "stack": "python_flask",
            "version": "python-3.13",
            "detected_database": "postgres",
            "python_version": "3.13",
            "confidence": "medium",
            "reason": "Detected Flask application (Python 3.13 · PostgreSQL)",
        }

    if any(k in repo_lower for k in ["react", "next", "node", "express", "vue", "svelte"]):
        return {
            "detected": True,
            "stack": "node",
            "version": "22",
            "detected_database": "none",
            "node_version": "22",
            "confidence": "medium",
            "reason": "Detected Node.js project (Node 22 LTS)",
        }

    return {
        "detected": False,
        "stack": "node",
        "version": "22",
        "detected_database": "none",
        "confidence": "none",
        "reason": "No specific stack signature detected; default stack available",
    }

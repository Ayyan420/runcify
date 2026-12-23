"""
Database import inspection and preparation module.

Validates and classifies uploaded database backups:
- Odoo backup ZIPs (with dump.sql and optional filestore/ directory)
- PostgreSQL custom format binary dumps (pg_dump -Fc / PGDMP)
- Plain SQL dumps (.sql, .txt) with PostgreSQL or MySQL dialect detection
- Gzip-compressed dumps (.sql.gz, .dump.gz)
- Native Runcify JSON backup envelopes
- Framework table signatures (Odoo ir_* / res_*, Django auth_* / django_*)
"""

import base64
import gzip
import zlib
import io
import json
import logging
import re
import secrets
import tarfile
import zipfile
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.cache import cache

from deployment_engine.database_backups import _wrap

logger = logging.getLogger(__name__)

TEMP_IMPORT_DIR = Path(settings.PRIVATE_MEDIA_ROOT) / "temp_imports"  # customer databases: never in the public media folder
IMPORT_TTL_SECONDS = 30 * 60  # 30 minutes to complete confirmation and import

ODOO_SIGNATURE_TABLES = {
    "ir_module_module",
    "ir_model",
    "ir_model_fields",
    "res_users",
    "res_partner",
    "res_company",
    "ir_attachment",
    "ir_config_parameter",
}

DJANGO_SIGNATURE_TABLES = {
    "django_migrations",
    "django_content_type",
    "auth_user",
    "auth_permission",
    "django_session",
}


def _extract_tables_from_sql(sql_sample: str) -> list[str]:
    """Finds table names defined in SQL sample via CREATE TABLE, COPY, or INSERT."""
    patterns = [
        r"(?:CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|COPY)\s+(?:\"?[a-zA-Z0-9_]+\"?\.)?\"?([a-zA-Z0-9_]+)\"?",
        r"INSERT\s+INTO\s+(?:\"?[a-zA-Z0-9_]+\"?\.)?\"?([a-zA-Z0-9_]+)\"?",
    ]
    tables = []
    seen = set()
    for pattern in patterns:
        for match in re.finditer(pattern, sql_sample, re.IGNORECASE):
            name = match.group(1).lower()
            if name not in seen and len(name) > 1 and not name.startswith("pg_"):
                seen.add(name)
                tables.append(name)
            if len(tables) >= 20:
                break
        if len(tables) >= 20:
            break
    return tables


def _is_zip_safe(zf: zipfile.ZipFile) -> bool:
    """Guards against Zip Slip vulnerabilities (relative paths, directory traversal)."""
    for name in zf.namelist():
        p = Path(name)
        if p.is_absolute() or ".." in p.parts:
            return False
    return True


def inspect_database_file(
    file_obj: Any,
    filename: str,
    target_project: Any = None,
) -> dict:
    """
    Inspects an uploaded file to verify if it is a valid database dump/archive.
    Returns a dictionary detailing detection status, format, size, tables, and warnings.
    """
    # Read up to 2MB sample for inspection while recording total size
    file_obj.seek(0, io.SEEK_END)
    size_bytes = file_obj.tell()
    file_obj.seek(0)

    if size_bytes == 0:
        return {
            "is_valid": False,
            "error": "The uploaded file is empty (0 bytes).",
            "detected_type": "empty",
            "detected_type_label": "Empty File",
            "database": "unknown",
            "size_bytes": 0,
        }

    sample = file_obj.read(min(size_bytes, 2 * 1024 * 1024))
    file_obj.seek(0)

    # 1. Check for native Runcify backup envelope
    try:
        envelope = json.loads(sample.decode("utf-8"))
        if isinstance(envelope, dict) and ("database" in envelope or "database_dump_b64" in envelope):
            is_odoo = envelope.get("stack") == "odoo"
            db = envelope.get("database", "postgres")
            has_filestore = bool(envelope.get("filestore_tar_gz_b64"))
            return {
                "is_valid": True,
                "error": None,
                "detected_type": "runcify_backup",
                "detected_type_label": "Runcify Platform Backup",
                "database": db,
                "has_filestore": has_filestore,
                "filestore_file_count": 1 if has_filestore else 0,
                "size_bytes": size_bytes,
                "sample_tables": [],
                "summary": f"Native Runcify backup envelope ({db}, {size_bytes / 1e6:.1f} MB)",
                "is_odoo": is_odoo,
                "is_django": False,
                "compatible_with_project": True,
                "compatibility_warning": None,
            }
    except Exception:
        pass

    # 2. Check for PostgreSQL custom dump format (pg_dump -Fc / -Ft)
    if sample.startswith(b"PGDMP"):
        compatible = True
        warning = None
        if target_project and target_project.database not in ("postgres", "none", "external"):
            compatible = False
            warning = f"Project uses {target_project.database}, but uploaded file is a PostgreSQL dump."
        return {
            "is_valid": True,
            "error": None,
            "detected_type": "postgres_custom",
            "detected_type_label": "PostgreSQL Custom Format Dump",
            "database": "postgres",
            "has_filestore": False,
            "filestore_file_count": 0,
            "size_bytes": size_bytes,
            "sample_tables": [],
            "summary": f"PostgreSQL custom format binary dump (pg_dump -Fc, {size_bytes / 1e6:.1f} MB)",
            "is_odoo": target_project.stack == "odoo" if target_project else False,
            "is_django": target_project.stack == "python_django" if target_project else False,
            "compatible_with_project": compatible,
            "compatibility_warning": warning,
        }

    # 3. Check for Gzip compression (e.g. dump.sql.gz, postgres.dump.gz)
    if sample.startswith(b"\x1f\x8b"):
        try:
            # A streaming decompressor: the sample is only the start of the file, and gzip.decompress()
            # would raise EOFError on any dump bigger than the sample.
            decompressed_sample = zlib.decompressobj(31).decompress(sample[:1024 * 1024], 4 * 1024 * 1024)
            if decompressed_sample.startswith(b"PGDMP"):
                return {
                    "is_valid": True,
                    "error": None,
                    "detected_type": "postgres_custom",
                    "detected_type_label": "PostgreSQL Custom Dump (Gzipped)",
                    "database": "postgres",
                    "has_filestore": False,
                    "filestore_file_count": 0,
                    "size_bytes": size_bytes,
                    "sample_tables": [],
                    "summary": f"Gzip-compressed PostgreSQL custom dump ({size_bytes / 1e6:.1f} MB)",
                    "is_odoo": False,
                    "is_django": False,
                    "compatible_with_project": True,
                    "compatibility_warning": None,
                }
            # Attempt plain SQL inspection on decompressed sample
            sql_text = decompressed_sample.decode("utf-8", errors="replace")
            tables = _extract_tables_from_sql(sql_text)
            if tables or "CREATE " in sql_text.upper() or "INSERT " in sql_text.upper() or "SET " in sql_text.upper():
                is_odoo = len(set(tables) & ODOO_SIGNATURE_TABLES) >= 2
                is_django = len(set(tables) & DJANGO_SIGNATURE_TABLES) >= 2
                return {
                    "is_valid": True,
                    "error": None,
                    "detected_type": "plain_sql",
                    "detected_type_label": "Plain SQL Dump (Gzipped)",
                    "database": "postgres" if ("postgres" in sql_text.lower() or is_odoo) else "mysql",
                    "has_filestore": False,
                    "filestore_file_count": 0,
                    "size_bytes": size_bytes,
                    "sample_tables": tables[:10],
                    "summary": f"Gzip-compressed SQL dump ({len(tables)} tables detected)",
                    "is_odoo": is_odoo,
                    "is_django": is_django,
                    "compatible_with_project": True,
                    "compatibility_warning": None,
                }
        except Exception:
            pass

    # 4. Check for ZIP archive (Odoo database backup with dump.sql and filestore)
    if sample.startswith(b"PK\x03\x04"):
        try:
            file_obj.seek(0)
            with zipfile.ZipFile(file_obj, "r") as zf:
                if not _is_zip_safe(zf):
                    return {
                        "is_valid": False,
                        "error": "The ZIP file contains unsafe relative file paths.",
                        "detected_type": "unsafe_zip",
                        "detected_type_label": "Unsafe Archive",
                        "database": "unknown",
                        "size_bytes": size_bytes,
                    }

                names = zf.namelist()
                has_dump_sql = any(
                    n == "dump.sql" or n.endswith("/dump.sql") or n.endswith(".sql") for n in names
                )
                filestore_files = [
                    n for n in names if ("filestore/" in n or n.startswith("filestore")) and not n.endswith("/")
                ]
                has_filestore = len(filestore_files) > 0

                # Read enclosed SQL sample
                sql_filename = next(
                    (n for n in names if n == "dump.sql" or n.endswith("/dump.sql") or n.endswith(".sql")),
                    None,
                )
                sample_tables: list[str] = []
                is_odoo = False
                is_django = False

                if sql_filename:
                    with zf.open(sql_filename) as sf:
                        sql_chunk = sf.read(512 * 1024).decode("utf-8", errors="replace")
                        sample_tables = _extract_tables_from_sql(sql_chunk)
                        is_odoo = len(set(sample_tables) & ODOO_SIGNATURE_TABLES) >= 2 or "ir_model" in sql_chunk
                        is_django = len(set(sample_tables) & DJANGO_SIGNATURE_TABLES) >= 2

                # If dump.sql or filestore or Odoo tables found:
                if has_dump_sql or has_filestore or is_odoo:
                    filestore_desc = f"with {len(filestore_files)} filestore attachments" if has_filestore else "database only (no filestore)"
                    label = "Odoo Database Archive (with Filestore)" if has_filestore else "Odoo Database Archive"
                    return {
                        "is_valid": True,
                        "error": None,
                        "detected_type": "odoo_zip",
                        "detected_type_label": label,
                        "database": "postgres",
                        "has_filestore": has_filestore,
                        "filestore_file_count": len(filestore_files),
                        "size_bytes": size_bytes,
                        "sample_tables": sample_tables[:10],
                        "summary": f"Odoo backup archive ({filestore_desc}, {size_bytes / 1e6:.1f} MB)",
                        "is_odoo": True,
                        "is_django": False,
                        "compatible_with_project": True,
                        "compatibility_warning": None,
                    }
                else:
                    return {
                        "is_valid": False,
                        "error": "The ZIP archive does not contain a recognizable database dump (e.g. dump.sql).",
                        "detected_type": "generic_zip",
                        "detected_type_label": "ZIP Archive (No SQL found)",
                        "database": "unknown",
                        "size_bytes": size_bytes,
                    }
        except zipfile.BadZipFile:
            return {
                "is_valid": False,
                "error": "The uploaded ZIP file appears to be corrupted or incomplete.",
                "detected_type": "corrupted_zip",
                "detected_type_label": "Corrupted ZIP Archive",
                "database": "unknown",
                "size_bytes": size_bytes,
            }

    # 5. Check for Plain Text SQL file
    try:
        sql_sample = sample.decode("utf-8")
    except UnicodeDecodeError:
        try:
            sql_sample = sample.decode("latin-1")
        except Exception:
            sql_sample = ""

    if sql_sample:
        upper_sample = sql_sample.upper()
        sql_indicators = [
            "CREATE TABLE",
            "INSERT INTO",
            "DROP TABLE",
            "ALTER TABLE",
            "COPY ",
            "SET CLIENT_ENCODING",
            "SET DEFAULT_TABLESPACE",
            "-- POSTGRESQL DATABASE DUMP",
            "-- MYSQL DUMP",
            "BEGIN;",
            "COMMIT;",
        ]
        has_sql_indicator = any(ind in upper_sample for ind in sql_indicators)
        tables = _extract_tables_from_sql(sql_sample)

        if has_sql_indicator or tables:
            is_odoo = len(set(tables) & ODOO_SIGNATURE_TABLES) >= 2 or "ir_model" in sql_sample
            is_django = len(set(tables) & DJANGO_SIGNATURE_TABLES) >= 2
            is_mysql = "ENGINE=INNODB" in upper_sample or "DEFAULT CHARSET=" in upper_sample or "-- MYSQL DUMP" in upper_sample
            db = "mysql" if is_mysql else "postgres"

            compatible = True
            warning = None
            if target_project:
                if is_mysql and target_project.database not in ("mysql", "mariadb"):
                    compatible = False
                    warning = f"Project database is {target_project.database}, but this SQL dump is for MySQL."
                elif not is_mysql and target_project.database in ("mysql", "mariadb"):
                    compatible = False
                    warning = f"Project database is {target_project.database}, but this SQL dump is for PostgreSQL."

            label = "Plain SQL Dump"
            if is_odoo:
                label = "Odoo Plain SQL Dump"
            elif is_django:
                label = "Django Plain SQL Dump"
            elif is_mysql:
                label = "MySQL Plain SQL Dump"
            else:
                label = "PostgreSQL Plain SQL Dump"

            return {
                "is_valid": True,
                "error": None,
                "detected_type": "plain_sql",
                "detected_type_label": label,
                "database": db,
                "has_filestore": False,
                "filestore_file_count": 0,
                "size_bytes": size_bytes,
                "sample_tables": tables[:10],
                "summary": f"{label} ({len(tables)} tables detected, {size_bytes / 1e6:.1f} MB)",
                "is_odoo": is_odoo,
                "is_django": is_django,
                "compatible_with_project": compatible,
                "compatibility_warning": warning,
            }

    # 6. Reject unsupported or binary files
    return {
        "is_valid": False,
        "error": "The uploaded file is not recognized as a valid database dump. Supported formats: Odoo backup ZIP, PostgreSQL custom dump (.dump), Plain SQL (.sql), or Gzipped SQL (.sql.gz).",
        "detected_type": "unknown",
        "detected_type_label": "Unrecognized Format",
        "database": "unknown",
        "size_bytes": size_bytes,
    }


def save_temp_import(file_obj: Any, filename: str, inspection: dict) -> str:
    """Saves the uploaded file to a temporary location and stores metadata in cache."""
    import_token = secrets.token_urlsafe(32)
    TEMP_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = TEMP_IMPORT_DIR / f"{import_token}.bin"

    file_obj.seek(0)
    with open(temp_path, "wb") as out_file:
        while chunk := file_obj.read(1024 * 1024):
            out_file.write(chunk)

    inspection["original_filename"] = filename
    inspection["temp_path"] = str(temp_path)
    cache.set(f"import_meta:{import_token}", inspection, timeout=IMPORT_TTL_SECONDS)
    return import_token


def get_temp_import(import_token: str) -> tuple[Path, dict] | None:
    """Retrieves temporary file path and cached inspection metadata."""
    meta = cache.get(f"import_meta:{import_token}")
    if not meta:
        return None
    path = Path(meta.get("temp_path", ""))
    if not path.exists() or not path.is_file():
        return None
    return path, meta


def delete_temp_import(import_token: str) -> None:
    """Removes temporary import file and cache entry."""
    meta = cache.get(f"import_meta:{import_token}")
    if meta and "temp_path" in meta:
        Path(meta["temp_path"]).unlink(missing_ok=True)
    cache.delete(f"import_meta:{import_token}")


def prepare_restore_payload(file_path: Path, inspection: dict, project: Any) -> bytes:
    """
    Transforms the uploaded file into the payload format expected by engine.restore_data().
    """
    detected_type = inspection.get("detected_type")

    # 1. Native Runcify backup envelope
    if detected_type == "runcify_backup":
        return file_path.read_bytes()

    # 2. Odoo Backup ZIP
    if detected_type == "odoo_zip":
        with zipfile.ZipFile(file_path, "r") as zf:
            names = zf.namelist()
            sql_name = next(
                (n for n in names if n == "dump.sql" or n.endswith("/dump.sql") or n.endswith(".sql")),
                None,
            )
            if not sql_name:
                raise ValueError("Odoo ZIP does not contain dump.sql")

            dump_sql_bytes = zf.read(sql_name)

            # Check if filestore exists
            filestore_members = [
                n for n in names if ("filestore/" in n or n.startswith("filestore")) and not n.endswith("/")
            ]

            if filestore_members:
                # Package filestore into a tar.gz
                tar_buf = io.BytesIO()
                with tarfile.open(fileobj=tar_buf, mode="w:gz") as tar:
                    for member_name in filestore_members:
                        data = zf.read(member_name)
                        # Normalise arcname under filestore/
                        idx = member_name.find("filestore")
                        arcname = member_name[idx:] if idx != -1 else member_name
                        ti = tarfile.TarInfo(name=arcname)
                        ti.size = len(data)
                        ti.mtime = 0
                        tar.addfile(ti, io.BytesIO(data))
                tar_buf.seek(0)
                filestore_tar_gz = tar_buf.read()

                # Build Odoo envelope
                wrapped_sql = _wrap("postgres", "plain-sql", dump_sql_bytes)
                envelope = {
                    "version": 1,
                    "stack": "odoo",
                    "database": "postgres",
                    "database_dump_b64": base64.b64encode(wrapped_sql).decode("ascii"),
                    "filestore_path": "/var/lib/odoo/filestore",
                    "filestore_tar_gz_b64": base64.b64encode(filestore_tar_gz).decode("ascii"),
                }
                return json.dumps(envelope).encode("utf-8")
            else:
                # Odoo database only, no filestore
                wrapped_sql = _wrap("postgres", "plain-sql", dump_sql_bytes)
                if project.stack == "odoo":
                    envelope = {
                        "version": 1,
                        "stack": "odoo",
                        "database": "postgres",
                        "database_dump_b64": base64.b64encode(wrapped_sql).decode("ascii"),
                        "filestore_path": "/var/lib/odoo/filestore",
                        "filestore_tar_gz_b64": "",
                    }
                    return json.dumps(envelope).encode("utf-8")
                return wrapped_sql

    # 3. PostgreSQL Custom Format Binary Dump (pg_dump -Fc)
    if detected_type == "postgres_custom":
        raw_bytes = file_path.read_bytes()
        if raw_bytes.startswith(b"\x1f\x8b"):
            raw_bytes = gzip.decompress(raw_bytes)
        return _wrap("postgres", "postgres-custom-dump", raw_bytes)

    # 4. Plain SQL
    raw_bytes = file_path.read_bytes()
    if raw_bytes.startswith(b"\x1f\x8b"):
        raw_bytes = gzip.decompress(raw_bytes)

    db_type = inspection.get("database", getattr(project, "database", "postgres"))
    if project.stack == "odoo":
        wrapped_sql = _wrap("postgres", "plain-sql", raw_bytes)
        envelope = {
            "version": 1,
            "stack": "odoo",
            "database": "postgres",
            "database_dump_b64": base64.b64encode(wrapped_sql).decode("ascii"),
            "filestore_path": "/var/lib/odoo/filestore",
            "filestore_tar_gz_b64": "",
        }
        return json.dumps(envelope).encode("utf-8")

    return _wrap(db_type, "plain-sql", raw_bytes)

"""Odoo Community and Odoo Enterprise databases are not interchangeable.

An Enterprise database has Enterprise modules (web_enterprise and more) installed; the Community image has none of them, so Odoo cannot start
on it. This module finds the edition of an uploaded dump (or of a backup) and refuses to put one edition's data into the other edition's
project. An unknown edition (an old backup, a non-Odoo file) is never blocked."""
import gzip
import io
import re
import zipfile
from pathlib import Path

ENTERPRISE, COMMUNITY = "enterprise", "community"
CHUNK = 8 * 1024 * 1024
SCAN_LIMIT = 2 * 1024 ** 3
# the installed web_enterprise module shows up as a row of ir_module_module (any dump format that is plain text)
MARKER = re.compile(rb"web_enterprise")
INSTALLED_ROW = re.compile(rb"web_enterprise[^\n]{0,400}?\binstalled\b|\binstalled\b[^\n]{0,400}?web_enterprise")
BASE_MARKER = re.compile(rb"\bir_module_module\b")


def edition_of_project(project) -> str:
    if getattr(project, "stack", "") != "odoo":
        return ""
    return ENTERPRISE if getattr(project, "edition", "community") == "enterprise" else COMMUNITY


def _stream(path: Path):
    """Yields decompressed bytes of a .sql, .sql.gz, .gz or Odoo backup .zip (its dump.sql). Anything else yields nothing."""
    name = path.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(path) as zf:
            member = next((n for n in zf.namelist() if n.endswith("dump.sql")), None)
            if member:
                with zf.open(member) as fh:
                    yield from iter(lambda: fh.read(CHUNK), b"")
        return
    opener = gzip.open if name.endswith(".gz") else open
    with opener(path, "rb") as fh:
        yield from iter(lambda: fh.read(CHUNK), b"")


def sniff(path: Path) -> str:
    """'enterprise' when web_enterprise is installed in the dump, 'community' when the module table is there without it, '' when unknown."""
    seen_modules, scanned, tail = False, 0, b""
    try:
        for chunk in _stream(Path(path)):
            data = tail + chunk
            if INSTALLED_ROW.search(data):
                return ENTERPRISE
            seen_modules = seen_modules or bool(BASE_MARKER.search(data))
            tail = data[-600:]
            scanned += len(chunk)
            if scanned > SCAN_LIMIT:
                return ""
    except (OSError, zipfile.BadZipFile, EOFError, gzip.BadGzipFile):
        return ""
    return COMMUNITY if seen_modules else ""


def mismatch_message(source_edition: str, target_project) -> str | None:
    target = edition_of_project(target_project)
    if not source_edition or not target or source_edition == target:
        return None
    if source_edition == ENTERPRISE:
        return ("This data comes from an Odoo Enterprise database, but this project is Odoo Community. The database has Enterprise modules installed that the Community image "
                "does not have, so Odoo could not start. Create the project as Enterprise, or restore a Community backup.")
    return ("This data comes from an Odoo Community database, but this project is Odoo Enterprise. Restore it into a Community project, then upgrade that project's edition "
            "through support, or create a new Enterprise project.")

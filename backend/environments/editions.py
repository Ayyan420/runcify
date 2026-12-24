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


_COPY = re.compile(rb"^COPY (?:public\.)?\"?ir_module_module\"? \(([^)]*)\) FROM stdin;", re.M)


def sniff_version(path: Path) -> str:
    """The Odoo major version of a dump ('17'), from the backup's own manifest or the installed version of its `base` module. '' when unknown."""
    import json

    path = Path(path)
    try:
        if path.name.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as zf:
                name = next((n for n in zf.namelist() if n.split("/")[-1] == "manifest.json"), None)
                if name and zf.getinfo(name).file_size < 5_000_000:
                    found = re.match(r"(?:saas[~-])?(\d{2})\b", str(json.loads(zf.read(name)).get("version", "")))
                    if found:
                        return found.group(1)
        rest, columns, scanned = b"", None, 0
        for chunk in _stream(path):
            scanned += len(chunk)
            data = rest + chunk
            if columns is None:
                start = _COPY.search(data)
                if not start:
                    rest = data[-4000:]
                    if scanned > SCAN_LIMIT:
                        return ""
                    continue
                columns = [c.strip().strip(b'"') for c in start.group(1).split(b",")]
                data = data[start.end():].lstrip(b"\r\n")
            lines = data.split(b"\n")
            rest = lines.pop()
            for line in lines:
                if line.startswith(b"\\."):
                    return ""
                row = dict(zip(columns, line.split(b"\t")))
                if row.get(b"name") == b"base":
                    found = re.match(rb"(\d{2})\.", row.get(b"latest_version", b""))
                    return found.group(1).decode() if found else ""
    except (OSError, ValueError, zipfile.BadZipFile, EOFError, gzip.BadGzipFile):
        pass
    return ""


def version_message(source_version: str, target_project) -> str | None:
    if getattr(target_project, "stack", "") != "odoo" or not source_version:
        return None
    target = re.match(r"\d{2}", target_project.stack_version or "")
    if not target or target.group(0) == source_version:
        return None
    return (f"This data comes from Odoo {source_version}, but this project runs Odoo {target.group(0)}. A database does not change version by itself, so Odoo could not start. "
            f"Import it into a project on Odoo {source_version}, or ask support for a version migration.")

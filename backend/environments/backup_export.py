"""Turns a stored backup into a zip people can use without this platform: dump.sql (or the database's own format) and the app's files.

An Odoo backup becomes the same layout Odoo's own "Backup" button makes (dump.sql + filestore/), so Odoo can restore it, and so can Import here."""

import base64
import io
import json
import tarfile
import zipfile

from deployment_engine.database_backups import _unwrap

_NAMES = {"plain-sql": "dump.sql", "postgres-custom-dump": "database.dump", "mongodb-archive-gzip": "mongodb.archive.gz", "rdb": "dump.rdb"}


def _copy_tar(archive: bytes, out: zipfile.ZipFile, folder: str, skip_levels: int = 0) -> None:
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for member in tar:
            parts = [p for p in member.name.split("/") if p not in ("", ".")]
            if member.isfile() and ".." not in parts and parts[skip_levels:]:
                out.writestr(folder + "/".join(parts[skip_levels:]), tar.extractfile(member).read())


def to_zip(data: bytes) -> bytes:
    try:
        bundle = json.loads(data.decode("utf-8"))
        assert isinstance(bundle, dict)
    except (UnicodeDecodeError, ValueError, AssertionError):
        bundle = {}
    dump = base64.b64decode(bundle["database_dump_b64"] or "") if "database_dump_b64" in bundle else data
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
        if dump:
            _, fmt, payload = _unwrap(dump)
            if fmt != "none":
                out.writestr(_NAMES.get(fmt, "database.dump"), payload)
        if bundle.get("files_tar_gz_b64"):
            _copy_tar(base64.b64decode(bundle["files_tar_gz_b64"]), out, "files/")
        if bundle.get("filestore_volume_tar_gz_b64"):  # <database name>/ab/abcdef: Odoo's own zip leaves the name out
            _copy_tar(base64.b64decode(bundle["filestore_volume_tar_gz_b64"]), out, "filestore/", skip_levels=1)
        elif bundle.get("filestore_tar_gz_b64"):
            _copy_tar(base64.b64decode(bundle["filestore_tar_gz_b64"]), out, "filestore/", skip_levels=1)
        if not out.namelist():
            out.writestr("README.txt", "This project keeps no data: it has no database and no files.\n")
    return buffer.getvalue()

"""
docs/dev/16-backup-schedules.md: where a BackupRecord's bytes actually go.
The operator picks the target in the Ops Panel (branding.PlatformConfig.
backup_target); this module is the only place that reads that choice and
talks to the underlying storage, mirroring how deployment_engine/adapter.py
is the one seam for engine calls.
"""

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from infrastructure.models import IntegrationCredential


class BackupStorageError(Exception):
    pass


def _credentials(service: str) -> dict:
    return {
        row.key: row.value
        for row in IntegrationCredential.objects.filter(service=service, is_active=True)
    }


def _object_key(environment, suffix: str = ".dump") -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"backups/{environment.project_id}/{environment.id}/{stamp}{suffix}"


def _platform_object_key(suffix: str = ".dump") -> str:
    # branding/platform_backup.py: Runcify's own database, not scoped to
    # any one customer environment, so this doesn't hang off _object_key's
    # project_id/environment_id path.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"platform-backups/{stamp}{suffix}"


class LocalDirectoryBackupStorage:
    """docs/install/07-secrets-and-integrations.md: self-hosted MVP default -- a directory on the app server's own disk."""

    def __init__(self, directory: str):
        self.directory = Path(directory or "/tmp/mysh-backups").resolve()

    def save(self, environment, data: bytes) -> tuple[str, int]:
        self.directory.mkdir(parents=True, exist_ok=True)
        file_path = self.directory / Path(_object_key(environment)).name
        file_path.write_bytes(data)
        return str(file_path), len(data)

    def read(self, storage_key: str) -> bytes:
        path = Path(storage_key)
        if not path.exists():
            raise BackupStorageError(f"Backup file not found at {storage_key}.")
        return path.read_bytes()

    def download_url(self, storage_key: str) -> str | None:
        # No signed-URL concept for a local path -- BackupDownloadView
        # streams the file directly instead of redirecting to this.
        return None

    def delete(self, storage_key: str) -> None:
        path = Path(storage_key)
        path.unlink(missing_ok=True)

    def save_platform(self, data: bytes) -> tuple[str, int]:
        self.directory.mkdir(parents=True, exist_ok=True)
        file_path = self.directory / Path(_platform_object_key()).name
        file_path.write_bytes(data)
        return str(file_path), len(data)


class S3BackupStorage:
    """
    S3-compatible object storage (AWS S3, Backblaze B2, Wasabi, MinIO,
    etc.) -- credentials come from the operator's `s3` IntegrationCredential
    rows (bucket, access_key_id, secret_access_key, region, endpoint_url).
    """

    def __init__(self, credentials: dict):
        missing = [k for k in ("bucket", "access_key_id", "secret_access_key") if not credentials.get(k)]
        if missing:
            raise BackupStorageError(
                f"S3 backup target is selected but missing credential(s): {', '.join(missing)}. "
                "Add them under Infrastructure > Integration credentials (service=S3-compatible storage)."
            )
        self.bucket = credentials["bucket"]
        self._client = self._make_client(credentials)

    @staticmethod
    def _make_client(credentials: dict):
        import boto3

        return boto3.client(
            "s3",
            aws_access_key_id=credentials["access_key_id"],
            aws_secret_access_key=credentials["secret_access_key"],
            region_name=credentials.get("region") or None,
            endpoint_url=credentials.get("endpoint_url") or None,
        )

    def save(self, environment, data: bytes) -> tuple[str, int]:
        key = _object_key(environment)
        self._client.put_object(Bucket=self.bucket, Key=key, Body=data)
        return key, len(data)

    def read(self, storage_key: str) -> bytes:
        try:
            obj = self._client.get_object(Bucket=self.bucket, Key=storage_key)
        except Exception as exc:  # botocore.exceptions.ClientError etc.
            raise BackupStorageError(f"Could not read backup '{storage_key}' from S3: {exc}") from exc
        return obj["Body"].read()

    def download_url(self, storage_key: str) -> str | None:
        return self._client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": storage_key}, ExpiresIn=300
        )

    def delete(self, storage_key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=storage_key)

    def save_platform(self, data: bytes) -> tuple[str, int]:
        key = _platform_object_key()
        self._client.put_object(Bucket=self.bucket, Key=key, Body=data)
        return key, len(data)


def get_backup_storage(platform):
    """
    Returns the storage backend for `platform.backup_target`, or raises
    BackupStorageError with a message safe to surface to the customer/ops
    user (never a raw stack trace) when the target isn't usable yet.
    """
    target = getattr(platform, "backup_target", None) or "local_directory"
    if target == "local_directory":
        return LocalDirectoryBackupStorage(getattr(platform, "backup_local_directory", "") or "")
    if target == "s3":
        return S3BackupStorage(_credentials("s3"))
    if target == "google_drive":
        raise BackupStorageError(
            "Google Drive is selected as the backup target but that integration isn't built yet -- "
            "switch to S3-compatible storage or a local directory in Platform configuration."
        )
    raise BackupStorageError(f"Unknown backup target '{target}'.")


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

"""
docs/dev/16-backup-schedules.md: where a BackupRecord's bytes actually go.
The operator picks the target in the Ops Panel (branding.PlatformConfig.
backup_target); this module is the only place that reads that choice and
talks to the underlying storage, mirroring how deployment_engine/adapter.py
is the one seam for engine calls.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import requests
from django.conf import settings

from infrastructure.models import IntegrationCredential

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
GOOGLE_DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"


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
        self.directory = Path(directory or settings.BACKUP_LOCAL_DIR).resolve()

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


class GoogleDriveBackupStorage:
    """
    Backup files stored in real Google Drive folders via a real OAuth app
    (Google Cloud Console "Web application" client) authorized once for
    offline access -- credentials come from the operator's `google_drive`
    IntegrationCredential rows (client_id, client_secret, refresh_token,
    and optionally folder_id to scope everything under one parent Drive
    folder instead of "My Drive"'s root). Get a refresh_token by running
    `manage.py google_drive_authorize` once and pasting its output here.

    Layout under that parent folder: one subfolder per project (named
    "{project name}-{short id}" so two customers naming a project the same
    thing never collide), with every backup for that project's
    environments landing directly in it -- whatever dump_data() produced
    for that stack (a plain DB dump, or for Odoo the DB+filestore envelope
    described in coolify_engine.py's _dump_odoo_data), named
    "{environment kind}-{branch}-{timestamp}.dump" so they're
    distinguishable at a glance without opening each one. Runcify's own
    platform backups (branding/platform_backup.py, not scoped to any
    customer project) get their own top-level "platform-backups" folder
    instead.

    Drive has no S3-style presigned-URL concept for a private file, so
    download_url() returns None and BackupDownloadView falls back to
    streaming bytes through read() instead of redirecting the client.
    """

    FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"

    def __init__(self, credentials: dict):
        missing = [k for k in ("client_id", "client_secret", "refresh_token") if not credentials.get(k)]
        if missing:
            raise BackupStorageError(
                f"Google Drive backup target is selected but missing credential(s): {', '.join(missing)}. "
                "Run `manage.py google_drive_authorize` once and add the results under "
                "Infrastructure > Integration credentials (service=Google Drive)."
            )
        self.client_id = credentials["client_id"]
        self.client_secret = credentials["client_secret"]
        self.refresh_token = credentials["refresh_token"]
        self.root_folder_id = credentials.get("folder_id") or None
        # Per-instance only -- avoids a find-or-create Drive round trip for
        # every backup of the same project within one process's lifetime.
        # A fresh instance is made per request/task, so this never goes stale.
        self._folder_cache: dict[str, str] = {}
        self._access_token_cache: str | None = None

    def _access_token(self) -> str:
        # One refresh token exchange per instance, not one per Drive API
        # call -- a single save() can otherwise need this 3x (folder
        # lookup, folder create, file upload), needlessly burning Google's
        # token-refresh rate limit.
        if self._access_token_cache:
            return self._access_token_cache
        res = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=15,
        )
        if res.status_code >= 400:
            raise BackupStorageError(f"Google Drive token refresh failed: {res.text[:300]}")
        token = res.json().get("access_token")
        if not token:
            raise BackupStorageError("Google Drive token refresh response had no access_token.")
        self._access_token_cache = token
        return token

    def _find_or_create_folder(self, name: str, parent_id: str | None) -> str:
        cache_key = f"{parent_id}/{name}"
        if cache_key in self._folder_cache:
            return self._folder_cache[cache_key]

        headers = {"Authorization": f"Bearer {self._access_token()}"}
        escaped_name = name.replace("'", "\\'")
        query = f"mimeType = '{self.FOLDER_MIME_TYPE}' and name = '{escaped_name}' and trashed = false"
        query += f" and '{parent_id}' in parents" if parent_id else " and 'root' in parents"
        res = requests.get(
            GOOGLE_DRIVE_FILES_URL, params={"q": query, "fields": "files(id)"}, headers=headers, timeout=15
        )
        if res.status_code >= 400:
            raise BackupStorageError(f"Google Drive folder lookup failed: {res.text[:300]}")
        existing = res.json().get("files") or []
        if existing:
            folder_id = existing[0]["id"]
        else:
            metadata = {"name": name, "mimeType": self.FOLDER_MIME_TYPE}
            if parent_id:
                metadata["parents"] = [parent_id]
            res = requests.post(GOOGLE_DRIVE_FILES_URL, json=metadata, headers=headers, timeout=15)
            if res.status_code >= 400:
                raise BackupStorageError(f"Google Drive folder creation failed: {res.text[:300]}")
            folder_id = res.json().get("id")
            if not folder_id:
                raise BackupStorageError("Google Drive folder creation response had no id.")

        self._folder_cache[cache_key] = folder_id
        return folder_id

    def _project_folder_id(self, project) -> str:
        folder_name = f"{project.name}-{str(project.id)[:8]}"
        return self._find_or_create_folder(folder_name, self.root_folder_id)

    def _upload(self, name: str, data: bytes, parent_id: str | None) -> str:
        metadata = {"name": name}
        if parent_id:
            metadata["parents"] = [parent_id]
        boundary = "runcify-backup-boundary"
        body = (
            f"--{boundary}\r\n"
            f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(metadata)}\r\n"
            f"--{boundary}\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode() + data + f"\r\n--{boundary}--".encode()
        res = requests.post(
            GOOGLE_DRIVE_UPLOAD_URL,
            params={"uploadType": "multipart", "fields": "id"},
            headers={
                "Authorization": f"Bearer {self._access_token()}",
                "Content-Type": f"multipart/related; boundary={boundary}",
            },
            data=body,
            timeout=60,
        )
        if res.status_code >= 400:
            raise BackupStorageError(f"Google Drive upload failed: {res.text[:300]}")
        file_id = res.json().get("id")
        if not file_id:
            raise BackupStorageError("Google Drive upload response had no file id.")
        return file_id

    def save(self, environment, data: bytes) -> tuple[str, int]:
        project = environment.project
        project_folder_id = self._project_folder_id(project)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        branch = getattr(environment, "branch", "") or environment.kind
        name = f"{environment.kind}-{branch}-{stamp}.dump"
        return self._upload(name, data, project_folder_id), len(data)

    def read(self, storage_key: str) -> bytes:
        res = requests.get(
            f"{GOOGLE_DRIVE_FILES_URL}/{storage_key}",
            params={"alt": "media"},
            headers={"Authorization": f"Bearer {self._access_token()}"},
            timeout=60,
        )
        if res.status_code == 404:
            raise BackupStorageError(f"Backup file '{storage_key}' no longer exists in Google Drive.")
        if res.status_code >= 400:
            raise BackupStorageError(f"Could not read backup '{storage_key}' from Google Drive: {res.text[:300]}")
        return res.content

    def download_url(self, storage_key: str) -> str | None:
        return None

    def delete(self, storage_key: str) -> None:
        res = requests.delete(
            f"{GOOGLE_DRIVE_FILES_URL}/{storage_key}",
            headers={"Authorization": f"Bearer {self._access_token()}"},
            timeout=15,
        )
        if res.status_code >= 400 and res.status_code != 404:
            raise BackupStorageError(f"Could not delete backup '{storage_key}' from Google Drive: {res.text[:300]}")

    def save_platform(self, data: bytes) -> tuple[str, int]:
        folder_id = self._find_or_create_folder("platform-backups", self.root_folder_id)
        return self._upload(Path(_platform_object_key()).name, data, folder_id), len(data)


_MAGIC = b"RCBK1"


def _backup_key() -> bytes:
    """32-byte AES key. BACKUP_ENCRYPTION_KEY if set, else derived from FIELD_ENCRYPTION_KEY."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from django.conf import settings

    secret = (getattr(settings, "BACKUP_ENCRYPTION_KEY", "") or settings.FIELD_ENCRYPTION_KEY).encode()
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"runcify-backup-v1").derive(secret)


def encrypt_backup(data: bytes) -> bytes:
    """AES-256-GCM. Authenticated, so a tampered or truncated backup is refused instead of restored."""
    import os

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    return _MAGIC + nonce + AESGCM(_backup_key()).encrypt(nonce, data, _MAGIC)


def decrypt_backup(blob: bytes) -> bytes:
    """Inverse of encrypt_backup. Backups written before encryption existed (no header) pass through unchanged."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(_MAGIC):
        return blob
    nonce, body = blob[len(_MAGIC) : len(_MAGIC) + 12], blob[len(_MAGIC) + 12 :]
    try:
        return AESGCM(_backup_key()).decrypt(nonce, body, _MAGIC)
    except InvalidTag as exc:
        raise BackupStorageError(
            "This backup could not be decrypted: it was modified, or BACKUP_ENCRYPTION_KEY / FIELD_ENCRYPTION_KEY has changed."
        ) from exc


class EncryptedBackupStorage:
    """Wraps any storage: bytes are encrypted before they leave this process and decrypted on the way back."""

    def __init__(self, inner):
        self.inner = inner

    # The size reported is the data's own size, not the slightly larger ciphertext.
    def save(self, environment, data: bytes):
        key, _ = self.inner.save(environment, encrypt_backup(data))
        return key, len(data)

    def save_platform(self, data: bytes):
        key, _ = self.inner.save_platform(encrypt_backup(data))
        return key, len(data)

    def read(self, storage_key: str) -> bytes:
        return decrypt_backup(self.inner.read(storage_key))

    def download_url(self, storage_key: str):
        return None  # a direct link would hand out ciphertext; the view streams the decrypted bytes instead

    def delete(self, storage_key: str) -> None:
        self.inner.delete(storage_key)


def get_copy_storage(platform):
    """Storage for the second copy, or None when no second copy is set up (or it equals the main target)."""
    target = getattr(platform, "backup_copy_target", "") or ""
    if not target or target == (getattr(platform, "backup_target", "") or "local_directory"):
        return None
    if target == "local_directory":
        inner = LocalDirectoryBackupStorage(getattr(platform, "backup_copy_local_directory", "") or "")
    elif target == "s3":
        inner = S3BackupStorage(_credentials("s3"))
    elif target == "google_drive":
        inner = GoogleDriveBackupStorage(_credentials("google_drive"))
    else:
        raise BackupStorageError(f"Unknown backup copy target '{target}'.")
    return EncryptedBackupStorage(inner)


def get_backup_storage(platform):
    """
    Returns the storage backend for `platform.backup_target`, or raises
    BackupStorageError with a message safe to surface to the customer/ops
    user (never a raw stack trace) when the target isn't usable yet.
    """
    target = getattr(platform, "backup_target", None) or "local_directory"
    if target == "local_directory":
        inner = LocalDirectoryBackupStorage(getattr(platform, "backup_local_directory", "") or "")
    elif target == "s3":
        inner = S3BackupStorage(_credentials("s3"))
    elif target == "google_drive":
        inner = GoogleDriveBackupStorage(_credentials("google_drive"))
    else:
        raise BackupStorageError(f"Unknown backup target '{target}'.")
    return EncryptedBackupStorage(inner)


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_backup(platform, backup, storage=None) -> bytes:
    """Read a backup from the main storage; if that fails and a second copy exists, read the copy instead."""
    storage = storage or get_backup_storage(platform)
    try:
        return storage.read(backup.storage_key)
    except Exception as first:  # noqa: BLE001
        if backup.copied_at and backup.copy_storage_key:
            second = get_copy_storage(platform)
            if second is not None:
                return second.read(backup.copy_storage_key)
        raise first

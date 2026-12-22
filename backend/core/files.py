"""Safe handling of files customers upload (receipts, ticket attachments)."""

import uuid

from django.http import FileResponse

_KINDS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif", "application/pdf": ".pdf"}


def sniff_kind(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def receipt_upload_to(instance, filename):
    """The stored name is random, so a customer's filename (and extension) never reaches disk."""
    return f"receipts/{uuid.uuid4().hex}"


def ticket_upload_to(instance, filename):
    return f"tickets/{uuid.uuid4().hex}"


def private_file_response(fieldfile, download_name: str = "file") -> FileResponse:
    """Serves a stored upload with the type taken from its own bytes.

    Images and PDFs may display in the browser; anything else downloads. The response forbids the
    browser from guessing a type and from running anything in it, whatever the file contains.
    """
    handle = fieldfile.open("rb")
    head = handle.read(16)
    handle.seek(0)
    kind = sniff_kind(head)
    response = FileResponse(handle, content_type=kind or "application/octet-stream")
    safe = "".join(c for c in download_name if c.isalnum() or c in "-_.")[:60] or "file"
    response["Content-Disposition"] = f'{"inline" if kind else "attachment"}; filename="{safe}{_KINDS.get(kind, "")}"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Cache-Control"] = "private, no-store"
    return response

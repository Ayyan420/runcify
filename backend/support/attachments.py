"""Validation and saving of ticket attachments. Type is judged by the file's own bytes, never its name."""

import os

from support.models import TicketAttachment

MAX_FILES = 3
MAX_BYTES = 5 * 1024 * 1024


class AttachmentError(ValueError):
    pass


def sniff(head: bytes, whole_small: bytes | None) -> str | None:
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
    if whole_small is not None and b"\x00" not in whole_small:
        try:
            whole_small.decode("utf-8")
            return "text/plain"  # logs and snippets
        except UnicodeDecodeError:
            return None
    return None


def validate(files) -> list[tuple]:
    if len(files) > MAX_FILES:
        raise AttachmentError(f"Attach at most {MAX_FILES} files.")
    checked = []
    for f in files:
        if f.size > MAX_BYTES:
            raise AttachmentError(f"{f.name} is larger than 5 MB.")
        head = f.read(16)
        f.seek(0)
        kind = sniff(head, f.read() if f.size <= MAX_BYTES else None)
        f.seek(0)
        if not kind:
            raise AttachmentError(f"{f.name} is not an image, PDF or text file.")
        checked.append((f, kind))
    return checked


def save(message, checked) -> None:
    for f, kind in checked:
        TicketAttachment.objects.create(message=message, file=f, name=os.path.basename(f.name)[:200], size=f.size, content_type=kind)

"""Document attachments (FR-INV-09): PDF/JPG/PNG up to 10 MB.

The real type is checked from the file's first bytes (not its name), files get
random names, and they are stored outside the web-served folders.
"""

import hashlib
import secrets
from pathlib import Path

from django.conf import settings

from apps.audit.services import record

from .models import Attachment

SIGNATURES = {
    b"%PDF-": ("application/pdf", ".pdf"),
    b"\x89PNG\r\n\x1a\n": ("image/png", ".png"),
    b"\xff\xd8\xff": ("image/jpeg", ".jpg"),
}


class AttachmentError(Exception):
    pass


def sniff(head: bytes):
    for sig, kind in SIGNATURES.items():
        if head.startswith(sig):
            return kind
    return None


def storage_dir() -> Path:
    root = Path(settings.PRIVATE_MEDIA_ROOT) / "attachments"
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_upload(document, upload, user):
    if upload.size > settings.ATTACHMENT_MAX_BYTES:
        raise AttachmentError(f"The file is larger than {settings.ATTACHMENT_MAX_BYTES // (1024 * 1024)} MB.")
    head = upload.read(16)
    upload.seek(0)
    kind = sniff(head)
    if kind is None:
        raise AttachmentError("Only PDF, JPG and PNG files can be attached.")
    content_type, ext = kind
    stored_name = secrets.token_hex(16) + ext
    digest = hashlib.sha256()
    path = storage_dir() / stored_name
    with path.open("wb") as fh:
        for chunk in upload.chunks():
            digest.update(chunk)
            fh.write(chunk)
    att = Attachment.objects.create(
        document=document,
        original_name=Path(upload.name).name[:200],
        stored_name=stored_name,
        content_type=content_type,
        size=upload.size,
        sha256=digest.hexdigest(),
        uploaded_by=user,
    )
    record(
        action="ATTACHMENT_ADD",
        module="inventory",
        user=user,
        object_type="stock_document",
        object_id=document.pk,
        object_repr=str(document),
        after={"file": att.original_name, "size": att.size, "sha256": att.sha256},
    )
    return att


def file_path(att) -> Path:
    return storage_dir() / att.stored_name

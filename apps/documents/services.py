from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Document

# Changing any of these invalidates an earlier verification.
VERIFICATION_RESET_FIELDS = ("file", "document_type", "document_number", "issue_date", "expiry_date")


@transaction.atomic
def create_document(*, uploaded_by, file, **fields):
    return Document.objects.create(
        uploaded_by=uploaded_by, file=file, original_filename=file.name[:255], **fields
    )


@transaction.atomic
def update_document(document, **fields):
    changed = False
    new_file = fields.pop("file", None)
    for name, value in fields.items():
        if name in VERIFICATION_RESET_FIELDS and getattr(document, name) != value:
            changed = True
        setattr(document, name, value)
    old_path = None
    if new_file is not None:
        old_path = document.file.name
        document.file = new_file
        document.original_filename = new_file.name[:255]
        changed = True
    if changed and document.is_verified:
        document.is_verified = False
        document.verified_by = None
        document.verified_at = None
        document.verification_remarks = ""
    document.save()
    if old_path and old_path != document.file.name:
        document.file.storage.delete(old_path)
    return document


@transaction.atomic
def verify_document(document, *, verified_by, remarks=""):
    document.is_verified = True
    document.verified_by = verified_by
    document.verified_at = timezone.now()
    document.verification_remarks = remarks
    document.save(update_fields=["is_verified", "verified_by", "verified_at",
                                 "verification_remarks", "updated_at"])
    if document.uploaded_by_id:
        from apps.notifications.constants import EventType
        from apps.notifications.service import notify

        notify(
            EventType.DOCUMENT_VERIFIED, [document.uploaded_by], related=document, actor=verified_by,
            context={"document_type": document.get_document_type_display(),
                     "owner": document.owner_label,
                     "actor_name": verified_by.get_full_name() or verified_by.username},
            dedupe_key=f"doc-verified:{document.pk}:{document.verified_at.isoformat()}",
        )
    return document


@transaction.atomic
def delete_document(document):
    path = document.file.name
    storage = document.file.storage
    document.delete()
    if path:
        storage.delete(path)


def expiring_queryset(queryset, days):
    """Documents already expired or expiring within `days` days (documents with an expiry date only)."""
    limit = timezone.localdate() + timedelta(days=max(0, days))
    return queryset.filter(expiry_date__isnull=False, expiry_date__lte=limit).order_by("expiry_date")

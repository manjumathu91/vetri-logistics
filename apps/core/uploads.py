import os
import uuid

from django.utils import timezone


def unique_upload_path(folder, filename):
    """Random, collision-free storage path; the user's file name is never used on disk."""
    ext = os.path.splitext(filename)[1].lower()
    return f"{folder}/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{ext}"

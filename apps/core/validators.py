import os

from django.conf import settings
from django.core.exceptions import ValidationError


SIGNATURES = {
    "pdf": (b"%PDF",),
    "png": (b"\x89PNG",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
}


def _content_matches_extension(file, ext):
    signatures = SIGNATURES.get(ext)
    if signatures is None:
        return True
    try:
        file.seek(0)
        head = file.read(8)
        file.seek(0)
    except (AttributeError, OSError, ValueError):
        return True  # cannot inspect (already closed or not seekable): rely on the other checks
    return any(head.startswith(sig) for sig in signatures)


def validate_upload(file):
    """Reusable validator for FileField/ImageField: extension whitelist, size limit and a check that the
    file's first bytes really match its extension (a renamed .exe is not a .pdf)."""
    ext = os.path.splitext(file.name)[1].lower().lstrip(".")
    allowed = [e.lower() for e in settings.ALLOWED_UPLOAD_EXTENSIONS]
    if ext not in allowed:
        raise ValidationError(
            f"Unsupported file type '.{ext}'. Allowed: {', '.join(allowed)}."
        )
    limit = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if file.size > limit:
        raise ValidationError(f"File too large. Maximum size is {settings.MAX_UPLOAD_SIZE_MB} MB.")
    if not _content_matches_extension(file, ext):
        raise ValidationError(f"The content of '{file.name}' does not match its '.{ext}' file type.")


PHOTO_EXTENSIONS = {"jpg", "jpeg", "png"}


def validate_photo(file):
    """Photos must be images (jpg/jpeg/png) and pass the general upload limits."""
    ext = os.path.splitext(file.name)[1].lower().lstrip(".")
    if ext not in PHOTO_EXTENSIONS:
        raise ValidationError(f"'{file.name}': photos must be {', '.join(sorted(PHOTO_EXTENSIONS))} files.")
    validate_upload(file)

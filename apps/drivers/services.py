from django.db import transaction

from apps.accounts import services as account_services
from apps.core.constants import Role

from .models import DriverProfile


@transaction.atomic
def create_driver(*, created_by, user=None, new_user=None, **profile_fields):
    """Create a profile for an existing DRIVER user, or create the login and profile together."""
    if new_user is not None:
        user = account_services.create_user(role=Role.DRIVER, **new_user)
    return DriverProfile.objects.create(user=user, created_by=created_by, **profile_fields)


@transaction.atomic
def update_driver(profile, **fields):
    """Apply updates. INACTIVE disables the login and revokes tokens; leaving INACTIVE re-enables it."""
    old_status = profile.status
    for name, value in fields.items():
        setattr(profile, name, value)
    profile.save()
    new_status = profile.status
    if new_status == DriverProfile.Status.INACTIVE and old_status != new_status:
        account_services.deactivate_user(profile.user)
    elif old_status == DriverProfile.Status.INACTIVE and new_status != old_status:
        profile.user.is_active = True
        profile.user.save(update_fields=["is_active"])
    return profile


def deactivate_driver(profile):
    return update_driver(profile, status=DriverProfile.Status.INACTIVE)


@transaction.atomic
def set_photo(profile, file):
    """Replace the photo; the previous file is removed from storage."""
    old = profile.photo.name if profile.photo else None
    profile.photo = file
    profile.save()
    if old and old != profile.photo.name:
        profile.photo.storage.delete(old)
    return profile


@transaction.atomic
def remove_photo(profile):
    old = profile.photo.name if profile.photo else None
    profile.photo = ""
    profile.save()
    if old:
        profile.photo.storage.delete(old)
    return profile

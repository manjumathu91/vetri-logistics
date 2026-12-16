"""Business logic for accounts. Views and serializers call these; they hold no rules themselves."""
import re

from django.db import transaction
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.core.constants import Role

from .models import User


def revoke_all_tokens(user):
    """Blacklist every outstanding refresh token so all devices must log in again."""
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


@transaction.atomic
def create_user(*, username, email, password, role, first_name="", last_name="", phone="", custom_role=None):
    return User.objects.create_user(
        username=username,
        email=email.lower(),
        password=password,
        role=role,
        first_name=first_name,
        last_name=last_name,
        phone=phone,
        custom_role=custom_role,
    )


@transaction.atomic
def set_password(user, new_password):
    user.set_password(new_password)
    user.save(update_fields=["password"])
    revoke_all_tokens(user)


@transaction.atomic
def deactivate_user(user):
    user.is_active = False
    user.save(update_fields=["is_active"])
    revoke_all_tokens(user)
    return user


PHONE_LOGIN_ROLES = (Role.DRIVER, Role.SUPERVISOR)
_INDIAN_MOBILE = re.compile(r"^[6-9]\d{9}$")


def indian_national_number(raw):
    """The 10-digit Indian mobile number inside `raw`, or None.

    Accepts 10 digits, +91 followed by 10 digits, 91 followed by 10 digits (spaces, dashes, brackets ignored).
    A leading 0 (0 + 10 digits) is also tolerated because users often type it."""
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if _INDIAN_MOBILE.match(digits) else None


def normalize_phone(raw):
    """Canonical stored form `+91XXXXXXXXXX` for an Indian mobile number; None when it is not one."""
    national = indian_national_number(raw)
    return f"+91{national}" if national else None


def phone_variants(raw):
    """Every spelling an Indian mobile number may already be stored with in the database. Existing records are
    never rewritten: login looks the number up in all of its spellings instead."""
    national = indian_national_number(raw)
    return [national, f"+91{national}", f"91{national}", f"0{national}"] if national else []


def find_login_user_by_phone(raw):
    """The ONE active Driver/Supervisor that owns this phone number, else None.

    None is also returned when the number belongs to an Admin/Manager (they sign in with username/email) or to more
    than one active Driver/Supervisor, so a shared number can never open the wrong account."""
    variants = phone_variants(raw)
    if not variants:
        return None
    matches = list(User.objects.filter(phone__in=variants, is_active=True, role__in=PHONE_LOGIN_ROLES)[:2])
    return matches[0] if len(matches) == 1 else None


def phone_in_use(raw, exclude_pk=None):
    """True when another Driver/Supervisor account already owns this phone number (any spelling, active or not)."""
    variants = phone_variants(raw)
    if not variants:
        return False
    qs = User.objects.filter(phone__in=variants, role__in=PHONE_LOGIN_ROLES)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()

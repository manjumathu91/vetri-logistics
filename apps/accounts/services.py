"""Business logic for accounts. Views and serializers call these; they hold no rules themselves."""
import hashlib
import re

from django.contrib.auth.password_validation import validate_password as run_password_validators
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.core.constants import Role

from .models import AdminPasswordReset, User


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


# --- One-time Admin password recovery (hosts without shell access) -------------------------------------------------
RESET_TOKEN_MIN_LENGTH = 32


class AdminResetError(Exception):
    """The recovery was refused. The message is safe to print: it never contains a password or a token."""


def find_admin_for_recovery(identifier):
    """The single ACTIVE Admin account named by `identifier` (exact username, or email ignoring case).

    Raises AdminResetError for anything else: unknown account, Manager/Supervisor/Driver, inactive account.
    The recovery never touches those, never reactivates an account and never creates one."""
    identifier = (identifier or "").strip()
    if not identifier:
        raise AdminResetError("No Admin username/email was given.")
    user = User.objects.filter(username=identifier).first()
    if user is None and "@" in identifier:
        user = User.objects.filter(email__iexact=identifier).first()
    if user is None:
        raise AdminResetError("No account matches the given username/email. Nothing was changed.")
    if user.role != Role.ADMIN:
        raise AdminResetError("That account is not an Admin account. Nothing was changed.")
    if not user.is_active:
        raise AdminResetError("That Admin account is inactive. Nothing was changed (it is not reactivated here).")
    return user


def token_fingerprint(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def redeem_admin_password_reset(*, identifier, token, new_password):
    """Set a new password for ONE existing Admin, once per token. Returns the user.

    * the token must be long and random (>= 32 characters) and must never have been redeemed before;
    * only an existing, active Admin can be targeted; every other account is refused;
    * the new password must pass the project's password validators;
    * the password is applied through set_password(), so all of that Admin's JWT refresh tokens are revoked;
    * nothing else is read or written (no other user, trip, vehicle or document is touched)."""
    token = token or ""
    if len(token) < RESET_TOKEN_MIN_LENGTH:
        raise AdminResetError(f"The reset token must be at least {RESET_TOKEN_MIN_LENGTH} characters long.")
    if not new_password:
        raise AdminResetError("No new password was given.")
    fingerprint = token_fingerprint(token)
    if AdminPasswordReset.objects.filter(token_fingerprint=fingerprint).exists():
        raise AdminResetError("This reset token has already been used. Generate a new token for another reset.")
    user = find_admin_for_recovery(identifier)
    try:
        run_password_validators(new_password, user=user)
    except DjangoValidationError as exc:
        raise AdminResetError("The new password was rejected: " + " ".join(exc.messages))
    try:
        with transaction.atomic():
            # The unique fingerprint is the race guard: of two concurrent redemptions only one can insert it.
            AdminPasswordReset.objects.create(token_fingerprint=fingerprint, user=user, username=user.get_username())
            set_password(user, new_password)
    except IntegrityError:
        raise AdminResetError("This reset token has already been used. Generate a new token for another reset.")
    return user


def describe_login_account(identifier):
    """Read-only facts about the account a web login identifier points to, for diagnostics. Never returns or
    prints the password hash, the salt or any secret. Returns a dict (`found` False when nothing matches)."""
    from django.contrib.auth.hashers import identify_hasher

    identifier = (identifier or "").strip()
    user = User.objects.filter(username=identifier).first()
    via = "username"
    if user is None and "@" in identifier:
        user = User.objects.filter(email__iexact=identifier).first()
        via = "email"
    if user is None:
        return {"found": False}
    info = {
        "found": True, "matched_by": via, "username": user.get_username(), "role": user.role,
        "is_active": user.is_active, "last_login": user.last_login,
        "has_usable_password": user.has_usable_password(),
        "hash_algorithm": None, "hash_current": None,
    }
    try:
        hasher = identify_hasher(user.password)
        info["hash_algorithm"] = hasher.algorithm
        info["hash_current"] = not hasher.must_update(user.password)
    except ValueError:
        info["hash_algorithm"] = "UNRECOGNISED"
    return info

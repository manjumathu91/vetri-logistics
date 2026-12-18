import re
from datetime import date

from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.serializers import UserCreateSerializer, UserSerializer
from apps.core.constants import Role

from . import services
from .models import DriverProfile

PROFILE_FIELDS = [
    "employee_code", "license_number", "license_type", "license_expiry", "date_of_birth",
    "address", "city", "blood_group", "emergency_contact_name", "emergency_contact_relationship",
    "emergency_contact_phone", "emergency_contact_alt_phone", "joining_date", "status",
]
EMERGENCY_FIELDS = [
    "emergency_contact_name", "emergency_contact_relationship",
    "emergency_contact_phone", "emergency_contact_alt_phone",
]
EMERGENCY_REQUIRED = {
    "emergency_contact_name": "Emergency contact name is required.",
    "emergency_contact_relationship": "Relationship to the driver is required.",
    "emergency_contact_phone": "Emergency contact phone number is required.",
}


def can_see_emergency_contact(user, profile, cache=None):
    """Admin, Manager, the Supervisor of a trip this driver is on, and the Driver themself - nobody else."""
    if not getattr(user, "is_authenticated", False):
        return False
    if user.role in (Role.ADMIN, Role.MANAGER):
        return True
    if user.role == Role.DRIVER:
        return profile.user_id == user.pk
    if user.role == Role.SUPERVISOR:
        from apps.trips.models import Trip

        if cache is None:
            return Trip.objects.filter(supervisor=user, driver=profile).exists()
        if "ids" not in cache:
            cache["ids"] = set(Trip.objects.filter(supervisor=user).values_list("driver_id", flat=True))
        return profile.pk in cache["ids"]
    return False


class DriverSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    license_expired = serializers.BooleanField(read_only=True)
    license_days_to_expiry = serializers.IntegerField(read_only=True)
    has_photo = serializers.SerializerMethodField()
    photo_url = serializers.SerializerMethodField()

    def get_has_photo(self, obj) -> bool:
        return bool(obj.photo)

    def get_photo_url(self, obj) -> str | None:
        """Authenticated API path (never a public media URL); fetch it with the bearer token."""
        return f"/api/v1/drivers/{obj.pk}/photo/" if obj.photo else None

    class Meta:
        model = DriverProfile
        fields = ["id", "user", *PROFILE_FIELDS, "has_photo", "photo_url", "license_expired", "license_days_to_expiry",
                  "created_at", "updated_at"]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None:  # no request context (internal use): never leak
            allowed = False
        else:
            cache = self.context.setdefault("_emergency_cache", {})
            allowed = can_see_emergency_contact(user, instance, cache)
        if not allowed:
            for name in EMERGENCY_FIELDS:
                data.pop(name, None)
        return data


PHOTO_MAX_MB = 5


class DriverPhotoSerializer(serializers.Serializer):
    photo = serializers.FileField()

    def validate_photo(self, file):
        from django.core.exceptions import ValidationError as DjangoValidationError

        from apps.core.validators import validate_photo

        try:
            validate_photo(file)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages)
        if file.size > PHOTO_MAX_MB * 1024 * 1024:
            raise serializers.ValidationError(f"Photo too large. Maximum size is {PHOTO_MAX_MB} MB.")
        return file


class _ProfileValidationMixin:
    def _check_emergency(self, attrs, require_all):
        """Name, relationship and primary phone are mandatory; the alternate phone is optional."""
        current = {n: getattr(self.instance, n, "") if self.instance else "" for n in EMERGENCY_FIELDS}
        merged = {**current, **{k: v for k, v in attrs.items() if k in EMERGENCY_FIELDS}}
        touched = require_all or any(k in attrs for k in EMERGENCY_FIELDS)
        if not touched:  # legacy rows stay editable (e.g. status change) until their contact is edited
            return
        errors = {n: [msg] for n, msg in EMERGENCY_REQUIRED.items() if not (merged.get(n) or "").strip()}
        phone, alt = (merged["emergency_contact_phone"] or "").strip(), (merged["emergency_contact_alt_phone"] or "").strip()
        if alt and phone and alt == phone and "emergency_contact_alt_phone" not in errors:
            errors["emergency_contact_alt_phone"] = ["Alternate number must differ from the primary number."]
        if errors:
            raise serializers.ValidationError(errors)

    def validate_employee_code(self, value):
        value = value.strip().upper()
        qs = DriverProfile.objects.filter(employee_code__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A driver with this employee code already exists.")
        return value

    def validate_license_number(self, value):
        value = re.sub(r"[\s-]", "", value).upper()
        qs = DriverProfile.objects.filter(license_number__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A driver with this licence number already exists.")
        return value

    def validate_date_of_birth(self, value):
        today = date.today()
        age = today.year - value.year - ((today.month, today.day) < (value.month, value.day))
        if age < 18:
            raise serializers.ValidationError("Driver must be at least 18 years old.")
        return value


class DriverNewUserSerializer(UserCreateSerializer):
    """Login details for creating the driver's user account together with the profile."""

    class Meta(UserCreateSerializer.Meta):
        fields = ["username", "email", "first_name", "last_name", "phone", "password"]


class DriverCreateSerializer(_ProfileValidationMixin, serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(role=Role.DRIVER), required=False
    )
    new_user = DriverNewUserSerializer(required=False)

    class Meta:
        model = DriverProfile
        fields = ["user", "new_user", *PROFILE_FIELDS]
        extra_kwargs = {"employee_code": {"validators": []}, "license_number": {"validators": []}}

    def validate(self, attrs):
        has_user, has_new = "user" in attrs, "new_user" in attrs
        if has_user == has_new:
            raise serializers.ValidationError("Provide exactly one of 'user' or 'new_user'.")
        if has_user and DriverProfile.objects.filter(user=attrs["user"]).exists():
            raise serializers.ValidationError({"user": "This user already has a driver profile."})
        self._check_emergency(attrs, require_all=True)
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        return services.create_driver(created_by=request.user, **validated_data)


class DriverUpdateSerializer(_ProfileValidationMixin, serializers.ModelSerializer):
    class Meta:
        model = DriverProfile
        fields = PROFILE_FIELDS
        extra_kwargs = {"employee_code": {"validators": []}, "license_number": {"validators": []}}

    def validate(self, attrs):
        self._check_emergency(attrs, require_all=False)
        return attrs

    def update(self, instance, validated_data):
        return services.update_driver(instance, **validated_data)

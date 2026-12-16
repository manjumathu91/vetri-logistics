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
    "address", "city", "blood_group", "emergency_contact_name", "emergency_contact_phone",
    "joining_date", "status",
]


class DriverSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    license_expired = serializers.BooleanField(read_only=True)
    license_days_to_expiry = serializers.IntegerField(read_only=True)

    class Meta:
        model = DriverProfile
        fields = ["id", "user", *PROFILE_FIELDS, "license_expired", "license_days_to_expiry",
                  "created_at", "updated_at"]
        read_only_fields = fields


class _ProfileValidationMixin:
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
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        return services.create_driver(created_by=request.user, **validated_data)


class DriverUpdateSerializer(_ProfileValidationMixin, serializers.ModelSerializer):
    class Meta:
        model = DriverProfile
        fields = PROFILE_FIELDS
        extra_kwargs = {"employee_code": {"validators": []}, "license_number": {"validators": []}}

    def update(self, instance, validated_data):
        return services.update_driver(instance, **validated_data)

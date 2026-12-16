from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.accounts.models import phone_validator
from apps.core.constants import Role
from apps.core.models import TimeStampedModel


class DriverProfile(TimeStampedModel):
    """Business details of a Driver. The login account is the linked User (role=DRIVER)."""

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        ON_LEAVE = "ON_LEAVE", "On leave"
        INACTIVE = "INACTIVE", "Inactive"

    class LicenseType(models.TextChoices):
        LMV = "LMV", "Light Motor Vehicle"
        HMV = "HMV", "Heavy Motor Vehicle"
        HGMV = "HGMV", "Heavy Goods Motor Vehicle"
        HPMV = "HPMV", "Heavy Passenger Motor Vehicle"
        OTHER = "OTHER", "Other"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="driver_profile"
    )
    employee_code = models.CharField(max_length=30, unique=True)
    license_number = models.CharField(max_length=30, unique=True)
    license_type = models.CharField(max_length=10, choices=LicenseType.choices)
    license_expiry = models.DateField()
    date_of_birth = models.DateField(null=True, blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    blood_group = models.CharField(max_length=5, blank=True)
    emergency_contact_name = models.CharField(max_length=100, blank=True)
    emergency_contact_phone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    joining_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["employee_code"]

    def __str__(self):
        return f"{self.employee_code} - {self.user.get_full_name() or self.user.username}"

    def clean(self):
        if self.user_id and self.user.role != Role.DRIVER:
            raise ValidationError({"user": "Linked user must have the DRIVER role."})

    @property
    def license_days_to_expiry(self):
        return (self.license_expiry - timezone.localdate()).days

    @property
    def license_expired(self):
        return self.license_expiry < timezone.localdate()

    @staticmethod
    def expiry_window(days):
        today = timezone.localdate()
        return today, today + timedelta(days=days)

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.uploads import unique_upload_path
from apps.core.validators import validate_upload

from .constants import DocumentType


def document_upload_path(instance, filename):
    return unique_upload_path("documents", filename)


class Document(TimeStampedModel):
    """A file (licence, RC, insurance, e-way bill ...) that belongs to exactly one driver, vehicle or trip."""

    class OwnerType(models.TextChoices):
        DRIVER = "DRIVER", "Driver"
        VEHICLE = "VEHICLE", "Vehicle"
        TRIP = "TRIP", "Trip"

    owner_type = models.CharField(max_length=10, choices=OwnerType.choices, db_index=True)
    driver = models.ForeignKey(
        "drivers.DriverProfile", null=True, blank=True, on_delete=models.CASCADE, related_name="documents"
    )
    vehicle = models.ForeignKey(
        "vehicles.Vehicle", null=True, blank=True, on_delete=models.CASCADE, related_name="documents"
    )
    trip = models.ForeignKey(
        "trips.Trip", null=True, blank=True, on_delete=models.CASCADE, related_name="documents"
    )
    document_type = models.CharField(max_length=25, choices=DocumentType.choices, db_index=True)
    document_number = models.CharField(max_length=60, blank=True)
    issue_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True, db_index=True)
    file = models.FileField(upload_to=document_upload_path, max_length=255, validators=[validate_upload])
    original_filename = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)

    is_verified = models.BooleanField(default=False, db_index=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_remarks = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(driver__isnull=False, vehicle__isnull=True, trip__isnull=True)
                    | Q(driver__isnull=True, vehicle__isnull=False, trip__isnull=True)
                    | Q(driver__isnull=True, vehicle__isnull=True, trip__isnull=False)
                ),
                name="document_has_exactly_one_owner",
            )
        ]

    def __str__(self):
        return f"{self.document_type} - {self.owner_label}"

    @property
    def owner_label(self):
        if self.driver_id:
            return str(self.driver)
        if self.vehicle_id:
            return str(self.vehicle)
        if self.trip_id:
            return str(self.trip)
        return "-"

    def save(self, *args, **kwargs):
        if self.driver_id:
            self.owner_type = self.OwnerType.DRIVER
        elif self.vehicle_id:
            self.owner_type = self.OwnerType.VEHICLE
        elif self.trip_id:
            self.owner_type = self.OwnerType.TRIP
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        return bool(self.expiry_date and self.expiry_date < timezone.localdate())

    @property
    def days_to_expiry(self):
        if not self.expiry_date:
            return None
        return (self.expiry_date - timezone.localdate()).days

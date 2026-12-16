from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel
from apps.core.uploads import unique_upload_path
from apps.core.validators import validate_upload

MAX_PHOTOS = 5


def inspection_photo_path(instance, filename):
    return unique_upload_path("inspections", filename)


class VehicleInspection(TimeStampedModel):
    """Mechanical inspection of a vehicle, recorded by a Supervisor (or Manager/Admin)."""

    class Condition(models.TextChoices):
        GOOD = "GOOD", "Good"
        FAIR = "FAIR", "Fair"
        POOR = "POOR", "Poor"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PASSED = "PASSED", "Passed"
        FAILED = "FAILED", "Failed"
        NEEDS_REPAIR = "NEEDS_REPAIR", "Needs repair"

    vehicle = models.ForeignKey("vehicles.Vehicle", on_delete=models.PROTECT, related_name="inspections")
    inspected_on = models.DateField(db_index=True)
    engine = models.CharField(max_length=4, choices=Condition.choices)
    tyres = models.CharField(max_length=4, choices=Condition.choices)
    brakes = models.CharField(max_length=4, choices=Condition.choices)
    lights = models.CharField(max_length=4, choices=Condition.choices)
    general = models.CharField(max_length=4, choices=Condition.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    remarks = models.TextField(blank=True)
    inspector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-inspected_on", "-id"]

    def __str__(self):
        return f"Inspection {self.pk} of vehicle {self.vehicle_id} ({self.status})"


class InspectionPhoto(TimeStampedModel):
    inspection = models.ForeignKey(VehicleInspection, on_delete=models.CASCADE, related_name="photos")
    file = models.FileField(upload_to=inspection_photo_path, max_length=255, validators=[validate_upload])
    original_filename = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["id"]

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models

from apps.core.models import TimeStampedModel
from apps.core.uploads import unique_upload_path
from apps.core.validators import validate_upload

MAX_PHOTOS_PER_UPDATE = 5
PHOTO_EXTENSIONS = {"jpg", "jpeg", "png"}


def update_photo_path(instance, filename):
    return unique_upload_path("trip-updates", filename)


class TripUpdate(TimeStampedModel):
    """A progress report posted by the Driver while the trip is IN_PROGRESS.
    Location is typed in by the Driver (no GPS tracking in this version)."""

    class UpdateType(models.TextChoices):
        PROGRESS = "PROGRESS", "Progress"
        LOCATION = "LOCATION", "Location"
        DELAY = "DELAY", "Delay"
        LOADING = "LOADING", "Loading"
        UNLOADING = "UNLOADING", "Unloading"
        REST_STOP = "REST_STOP", "Rest stop"
        OTHER = "OTHER", "Other"

    trip = models.ForeignKey("trips.Trip", on_delete=models.CASCADE, related_name="updates")
    update_type = models.CharField(max_length=12, choices=UpdateType.choices, db_index=True)
    location_text = models.CharField(max_length=255, blank=True)
    progress_percent = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(100)]
    )
    odometer_km = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["trip", "-created_at"], name="tripupdate_trip_time_idx")]

    def __str__(self):
        return f"{self.update_type} on trip {self.trip_id}"


class TripUpdateAttachment(TimeStampedModel):
    update = models.ForeignKey(TripUpdate, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to=update_photo_path, max_length=255, validators=[validate_upload])
    original_filename = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["id"]

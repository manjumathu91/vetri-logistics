from django.conf import settings
from django.db import models

from apps.accounts.models import phone_validator
from apps.core.models import TimeStampedModel


class SOSAlert(TimeStampedModel):
    """Emergency raised by a Driver. This is an INTERNAL company alert: the system notifies the Manager,
    the trip's Supervisor and the Admin. It never contacts the police or any external emergency service."""

    class Category(models.TextChoices):
        VEHICLE_BREAKDOWN = "VEHICLE_BREAKDOWN", "Vehicle breakdown"
        ROAD_ACCIDENT = "ROAD_ACCIDENT", "Road accident"
        TYRE_MECHANICAL = "TYRE_MECHANICAL", "Tyre/mechanical problem"
        DRIVER_HEALTH = "DRIVER_HEALTH", "Driver health emergency"
        SECURITY_SAFETY = "SECURITY_SAFETY", "Security/safety issue"
        CARGO_EMERGENCY = "CARGO_EMERGENCY", "Cargo emergency"
        POLICE_ASSISTANCE = "POLICE_ASSISTANCE", "Police assistance"
        POLICE_CASE = "POLICE_CASE", "Police case"
        OTHER = "OTHER", "Other Emergency"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        ACKNOWLEDGED = "ACKNOWLEDGED", "Acknowledged"
        RESOLVED = "RESOLVED", "Resolved"

    raised_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sos_alerts")
    driver = models.ForeignKey(
        "drivers.DriverProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="sos_alerts"
    )
    # Optional on purpose: an emergency must never be blocked because the driver has no active trip.
    trip = models.ForeignKey(
        "trips.Trip", null=True, blank=True, on_delete=models.PROTECT, related_name="sos_alerts"
    )
    category = models.CharField(max_length=20, choices=Category.choices, db_index=True)
    description = models.TextField()
    location_text = models.CharField(max_length=255)  # typed by the driver, no GPS
    contact_phone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    # Optional vehicle the driver names (e.g. a vehicle other than the trip's). Free text, format-checked by the API.
    vehicle_reference = models.CharField(max_length=20, blank=True)

    status = models.CharField(max_length=15, choices=Status.choices, default=Status.OPEN, db_index=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_summary = models.TextField(blank=True)
    reminder_count = models.PositiveSmallIntegerField(default=0)
    last_reminder_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status", "-created_at"], name="sos_status_time_idx")]

    def __str__(self):
        return f"SOS {self.pk} {self.category} ({self.status})"


class SOSAction(TimeStampedModel):
    """Action-taken history. System entries (raised, acknowledged, resolved, reminder) and entries
    written by staff or the driver. 'Police informed' is only a record typed in by a person."""

    class ActionType(models.TextChoices):
        # written by the system
        RAISED = "RAISED", "SOS raised"
        ACKNOWLEDGED = "ACKNOWLEDGED", "Acknowledged"
        RESOLVED = "RESOLVED", "Resolved"
        REMINDER_SENT = "REMINDER_SENT", "Reminder sent"
        # written by Admin / Manager / Supervisor
        CALLED_DRIVER = "CALLED_DRIVER", "Called the driver"
        MECHANIC_ARRANGED = "MECHANIC_ARRANGED", "Mechanic arranged"
        REPLACEMENT_VEHICLE = "REPLACEMENT_VEHICLE", "Replacement vehicle arranged"
        MEDICAL_HELP_ARRANGED = "MEDICAL_HELP_ARRANGED", "Medical help arranged"
        POLICE_INFORMED = "POLICE_INFORMED", "Police informed (recorded manually by staff)"
        CUSTOMER_INFORMED = "CUSTOMER_INFORMED", "Customer informed"
        NOTE = "NOTE", "Note"
        # written by the Driver
        DRIVER_NOTE = "DRIVER_NOTE", "Driver update"

    alert = models.ForeignKey(SOSAlert, on_delete=models.CASCADE, related_name="actions")
    action_type = models.CharField(max_length=25, choices=ActionType.choices)
    description = models.TextField(blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.action_type} on SOS {self.alert_id}"


STAFF_ACTION_TYPES = (
    SOSAction.ActionType.CALLED_DRIVER, SOSAction.ActionType.MECHANIC_ARRANGED,
    SOSAction.ActionType.REPLACEMENT_VEHICLE, SOSAction.ActionType.MEDICAL_HELP_ARRANGED,
    SOSAction.ActionType.POLICE_INFORMED, SOSAction.ActionType.CUSTOMER_INFORMED,
    SOSAction.ActionType.NOTE,
)

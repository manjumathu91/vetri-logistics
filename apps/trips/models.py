from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.accounts.models import phone_validator
from apps.core.models import TimeStampedModel

from .constants import NEXT_ACTION_ROLE, CargoCondition, HistoryAction, HistoryStage, TripStatus


class Trip(TimeStampedModel):
    trip_no = models.CharField(max_length=30, unique=True)
    origin = models.CharField(max_length=200)
    destination = models.CharField(max_length=200)
    scheduled_start = models.DateTimeField(db_index=True)
    scheduled_end = models.DateTimeField(null=True, blank=True)
    cargo_description = models.TextField()
    cargo_weight_tons = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    customer_name = models.CharField(max_length=150, blank=True)
    customer_phone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    distance_km = models.PositiveIntegerField(null=True, blank=True)
    remarks = models.TextField(blank=True)

    status = models.CharField(
        max_length=25, choices=TripStatus.choices, default=TripStatus.CREATED, db_index=True
    )
    # Incremented on every rejection; verification and notifications are per round.
    round_no = models.PositiveSmallIntegerField(default=1)
    # Incremented every time a completion is returned for correction (post-trip workflow).
    completion_round = models.PositiveSmallIntegerField(default=1)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_trips"
    )
    supervisor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="supervised_trips",
    )
    driver = models.ForeignKey(
        "drivers.DriverProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="trips"
    )
    vehicle = models.ForeignKey("vehicles.Vehicle", on_delete=models.PROTECT, related_name="trips")

    supervisor_assigned_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    manager_decided_at = models.DateTimeField(null=True, blank=True)
    admin_decided_at = models.DateTimeField(null=True, blank=True)

    start_odometer_km = models.PositiveIntegerField(null=True, blank=True)
    actual_start = models.DateTimeField(null=True, blank=True)
    end_odometer_km = models.PositiveIntegerField(null=True, blank=True)
    actual_end = models.DateTimeField(null=True, blank=True)  # when the driver recorded the ending reading
    completed_at = models.DateTimeField(null=True, blank=True)  # when the completion report was filed
    closed_at = models.DateTimeField(null=True, blank=True)  # when the Admin closed the trip

    class Meta:
        ordering = ["-scheduled_start", "-id"]

    def __str__(self):
        return self.trip_no

    @property
    def effective_end(self):
        return self.scheduled_end or self.scheduled_start + timedelta(
            hours=settings.TRIP_DEFAULT_DURATION_HOURS
        )

    @property
    def next_action_by(self):
        return NEXT_ACTION_ROLE.get(self.status)

    @property
    def can_start(self):
        """The ONLY status that allows a driver to start is Admin-approved."""
        return self.status == TripStatus.ADMIN_APPROVED and self.driver_id is not None

    @property
    def distance_travelled_km(self):
        if self.start_odometer_km is None or self.end_odometer_km is None:
            return None
        return self.end_odometer_km - self.start_odometer_km

    @property
    def trip_date(self):
        return timezone.localtime(self.scheduled_start).date()


class TripVerification(TimeStampedModel):
    """Supervisor's checklist. Only the latest `is_current` record counts; it is invalidated
    whenever the trip details, driver or vehicle change, or the trip is rejected."""

    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="verifications")
    round_no = models.PositiveSmallIntegerField()
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    trip_details_ok = models.BooleanField()
    driver_ok = models.BooleanField()
    vehicle_ok = models.BooleanField()
    documents_ok = models.BooleanField()
    # Mandatory vehicle inspection. Rows created before this field existed keep True (additive migration).
    inspection_ok = models.BooleanField(default=True)
    remarks = models.TextField(blank=True)
    system_checks = models.JSONField(default=dict, blank=True)  # automated findings at that moment
    is_current = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    @property
    def is_passed(self):
        return all((self.trip_details_ok, self.driver_ok, self.vehicle_ok, self.documents_ok, self.inspection_ok))


class TripApprovalHistory(TimeStampedModel):
    """Append-only audit trail of everything that happens to a trip, including every rejection reason."""

    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="history")
    round_no = models.PositiveSmallIntegerField()
    stage = models.CharField(max_length=12, choices=HistoryStage.choices)
    action = models.CharField(max_length=25, choices=HistoryAction.choices)
    from_status = models.CharField(max_length=25, choices=TripStatus.choices)
    to_status = models.CharField(max_length=25, choices=TripStatus.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    reason = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name_plural = "trip approval history"


class TripCompletionReport(TimeStampedModel):
    """Final report filed by the Driver when the trip is completed (one per trip)."""

    trip = models.OneToOneField(Trip, on_delete=models.CASCADE, related_name="completion_report")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    delivered_at = models.DateTimeField()
    cargo_condition = models.CharField(max_length=25, choices=CargoCondition.choices)
    receiver_name = models.CharField(max_length=150)
    receiver_phone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    summary = models.TextField()
    delivery_notes = models.TextField(blank=True)
    delay_reason = models.TextField(blank=True)

    def __str__(self):
        return f"Completion report for {self.trip_id}"


class TripCompletionVerification(TimeStampedModel):
    """Supervisor's check of the Driver's completion information (post-trip step 8). Only the current
    record of the current completion round counts; it is voided when the completion is returned."""

    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="completion_verifications")
    completion_round = models.PositiveSmallIntegerField()
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    information_ok = models.BooleanField(help_text="Report, receiver, times and kilometre readings are correct.")
    cargo_ok = models.BooleanField(help_text="Cargo delivered as reported (condition and quantity).")
    attachments_ok = models.BooleanField(help_text="Photos / documents / expenses reviewed.")
    remarks = models.TextField(blank=True)
    is_current = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    @property
    def is_passed(self):
        return all((self.information_ok, self.cargo_ok, self.attachments_ok))

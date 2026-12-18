from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.accounts.models import phone_validator
from apps.core.models import TimeStampedModel
from apps.core.uploads import unique_upload_path
from apps.core.validators import validate_upload

MAX_PHOTOS = 5


def issue_photo_path(instance, filename):
    return unique_upload_path("mechanical/issues", filename)


def expense_file_path(instance, filename):
    return unique_upload_path("mechanical/expenses", filename)


class MechanicalIssue(TimeStampedModel):
    """A breakdown / mechanical problem reported by the Driver during a trip."""

    class Category(models.TextChoices):
        ENGINE = "ENGINE", "Engine"
        TYRE = "TYRE", "Tyre"
        BRAKE = "BRAKE", "Brake"
        ELECTRICAL = "ELECTRICAL", "Electrical"
        TRANSMISSION = "TRANSMISSION", "Transmission / clutch"
        SUSPENSION = "SUSPENSION", "Suspension"
        COOLING = "COOLING", "Cooling"
        FUEL_SYSTEM = "FUEL_SYSTEM", "Fuel system"
        BODY = "BODY", "Body"
        OTHER = "OTHER", "Other"

    class Severity(models.TextChoices):
        MINOR = "MINOR", "Minor"
        MAJOR = "MAJOR", "Major"
        CRITICAL = "CRITICAL", "Critical (vehicle cannot move)"

    class Status(models.TextChoices):
        REPORTED = "REPORTED", "Reported"
        UNDER_REPAIR = "UNDER_REPAIR", "Under repair"
        RESOLVED = "RESOLVED", "Resolved"

    trip = models.ForeignKey("trips.Trip", on_delete=models.PROTECT, related_name="mechanical_issues")
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    category = models.CharField(max_length=15, choices=Category.choices, db_index=True)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.MINOR)
    description = models.TextField()
    location_text = models.CharField(max_length=255, blank=True)  # typed by the driver, no GPS
    odometer_km = models.PositiveIntegerField(null=True, blank=True)
    mechanic = models.ForeignKey(
        "mechanics.Mechanic", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    mechanic_name = models.CharField(max_length=150, blank=True)   # roadside mechanic not in the directory
    mechanic_phone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.REPORTED, db_index=True)
    repair_details = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.get_category_display()} issue on trip {self.trip_id}"


class IssueAttachment(TimeStampedModel):
    issue = models.ForeignKey(MechanicalIssue, on_delete=models.CASCADE, related_name="photos")
    file = models.FileField(upload_to=issue_photo_path, max_length=255, validators=[validate_upload])
    original_filename = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["id"]


class MechanicalExpense(TimeStampedModel):
    """Repair expense. `status` is the business outcome (Pending / Approved / Rejected, decided by the
    Manager only); `stage` tracks where a pending expense is in the Driver -> Supervisor -> Manager chain."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        RETURNED = "RETURNED", "Returned to driver for correction"

    class Stage(models.TextChoices):
        DRIVER_SUBMITTED = "DRIVER_SUBMITTED", "Submitted by driver"
        SUPERVISOR_VERIFIED = "SUPERVISOR_VERIFIED", "Verified by supervisor"
        SUBMITTED_TO_MANAGER = "SUBMITTED_TO_MANAGER", "Submitted to manager"

    issue = models.ForeignKey(MechanicalIssue, on_delete=models.PROTECT, related_name="expenses")
    trip = models.ForeignKey("trips.Trip", on_delete=models.PROTECT, related_name="mechanical_expenses")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    mechanic = models.ForeignKey(
        "mechanics.Mechanic", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    mechanic_name = models.CharField(max_length=150, blank=True)
    repair_details = models.TextField()
    amount = models.DecimalField(
        max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    expense_date = models.DateField()
    bill_number = models.CharField(max_length=60, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.DRIVER_SUBMITTED, db_index=True)
    version = models.PositiveSmallIntegerField(default=1)
    previous = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="revisions"
    )

    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_remarks = models.TextField(blank=True)
    submitted_to_manager_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_remarks = models.TextField(blank=True)  # approval remarks or the rejection reason

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="mechanical_expense_amount_positive"),
        ]

    def __str__(self):
        return f"Expense {self.pk} ({self.amount}) {self.status}"


class ExpenseAttachment(TimeStampedModel):
    class Kind(models.TextChoices):
        BILL = "BILL", "Bill / invoice"
        PHOTO = "PHOTO", "Photo"

    expense = models.ForeignKey(MechanicalExpense, on_delete=models.CASCADE, related_name="attachments")
    kind = models.CharField(max_length=6, choices=Kind.choices)
    file = models.FileField(upload_to=expense_file_path, max_length=255, validators=[validate_upload])
    original_filename = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["id"]


class ExpenseApprovalHistory(TimeStampedModel):
    """Append-only audit trail for an expense. Separate from trip approval history on purpose."""

    class Action(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted by driver"
        RESUBMITTED = "RESUBMITTED", "Resubmitted by driver"
        VERIFIED = "VERIFIED", "Verified by supervisor"
        SUBMITTED_TO_MANAGER = "SUBMITTED_TO_MANAGER", "Submitted to manager"
        APPROVED = "APPROVED", "Approved by manager"
        REJECTED = "REJECTED", "Rejected by manager"
        RETURNED_TO_DRIVER = "RETURNED_TO_DRIVER", "Returned to driver by supervisor"

    expense = models.ForeignKey(MechanicalExpense, on_delete=models.CASCADE, related_name="history")
    action = models.CharField(max_length=25, choices=Action.choices)
    status_after = models.CharField(max_length=10, choices=MechanicalExpense.Status.choices)
    stage_after = models.CharField(max_length=20, choices=MechanicalExpense.Stage.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reason = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name_plural = "expense approval history"

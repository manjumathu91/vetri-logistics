from django.db import models

from apps.core.constants import Role


class TripStatus(models.TextChoices):
    CREATED = "CREATED", "Created"
    ASSIGNED_TO_SUPERVISOR = "ASSIGNED_TO_SUPERVISOR", "Assigned to supervisor"
    SUBMITTED_TO_MANAGER = "SUBMITTED_TO_MANAGER", "Submitted to manager"
    MANAGER_APPROVED = "MANAGER_APPROVED", "Approved by manager (awaiting admin)"
    MANAGER_REJECTED = "MANAGER_REJECTED", "Rejected by manager"
    MANAGER_CORRECTION = "MANAGER_CORRECTION", "Correction requested by manager"
    ADMIN_APPROVED = "ADMIN_APPROVED", "Approved by admin"
    ADMIN_REJECTED = "ADMIN_REJECTED", "Rejected by admin"
    IN_PROGRESS = "IN_PROGRESS", "In progress"
    COMPLETED = "COMPLETED", "Completed"
    CANCELLED = "CANCELLED", "Cancelled"
    # Post-trip workflow (steps 8-10): Driver completes -> Supervisor verifies -> Manager reviews -> Admin closes.
    COMPLETION_SUBMITTED = "COMPLETION_SUBMITTED", "Completion submitted to manager"
    COMPLETION_APPROVED = "COMPLETION_APPROVED", "Completion approved by manager (awaiting admin closure)"
    COMPLETION_RETURNED = "COMPLETION_RETURNED", "Completion returned for correction"
    CLOSED = "CLOSED", "Closed"


S = TripStatus

# Statuses in which the assigned Supervisor works on the trip (verify, assign driver, submit).
# A rejected trip returns here so the Supervisor can correct it and resubmit.
SUPERVISOR_STAGE = (S.ASSIGNED_TO_SUPERVISOR, S.MANAGER_CORRECTION, S.ADMIN_REJECTED)
# Statuses in which the Manager may edit trip details or (re)assign the Supervisor.
MANAGER_EDITABLE = (S.CREATED, S.ASSIGNED_TO_SUPERVISOR, S.MANAGER_CORRECTION, S.ADMIN_REJECTED)
# Statuses that occupy the driver and vehicle for schedule-conflict checks.
BLOCKING = (S.SUBMITTED_TO_MANAGER, S.MANAGER_APPROVED, S.ADMIN_APPROVED, S.IN_PROGRESS)
CANCELLABLE = (
    S.CREATED, S.ASSIGNED_TO_SUPERVISOR, S.SUBMITTED_TO_MANAGER, S.MANAGER_APPROVED,
    S.MANAGER_CORRECTION, S.ADMIN_APPROVED, S.ADMIN_REJECTED,
)
# Every status in which the Driver has finished the trip (a completion report exists). COMPLETED itself means
# "completed by the Driver, awaiting the Supervisor's completion verification".
COMPLETION_STATES = (
    S.COMPLETED, S.COMPLETION_SUBMITTED, S.COMPLETION_APPROVED, S.COMPLETION_RETURNED, S.CLOSED,
)
# Statuses in which the assigned Supervisor (re)verifies the completion information.
COMPLETION_SUPERVISOR_STAGE = (S.COMPLETED, S.COMPLETION_RETURNED)
# Who has to act next (for "pending my action" filters and dashboards).
NEXT_ACTION_ROLE = {
    S.CREATED: Role.MANAGER,
    S.ASSIGNED_TO_SUPERVISOR: Role.SUPERVISOR,
    S.SUBMITTED_TO_MANAGER: Role.MANAGER,
    S.MANAGER_APPROVED: Role.ADMIN,
    S.MANAGER_CORRECTION: Role.SUPERVISOR,
    S.ADMIN_REJECTED: Role.SUPERVISOR,
    S.ADMIN_APPROVED: Role.DRIVER,
    S.IN_PROGRESS: Role.DRIVER,
    S.COMPLETED: Role.SUPERVISOR,
    S.COMPLETION_RETURNED: Role.SUPERVISOR,
    S.COMPLETION_SUBMITTED: Role.MANAGER,
    S.COMPLETION_APPROVED: Role.ADMIN,
}


class HistoryStage(models.TextChoices):
    MANAGER = "MANAGER", "Manager"
    SUPERVISOR = "SUPERVISOR", "Supervisor"
    ADMIN = "ADMIN", "Admin"
    DRIVER = "DRIVER", "Driver"


class HistoryAction(models.TextChoices):
    CREATED = "CREATED", "Created"
    UPDATED = "UPDATED", "Details updated"
    SUPERVISOR_ASSIGNED = "SUPERVISOR_ASSIGNED", "Supervisor assigned"
    DRIVER_ASSIGNED = "DRIVER_ASSIGNED", "Driver assigned"
    VERIFIED = "VERIFIED", "Verification recorded"
    SUBMITTED = "SUBMITTED", "Submitted to manager"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    CORRECTION_REQUESTED = "CORRECTION_REQUESTED", "Correction requested"
    CANCELLED = "CANCELLED", "Cancelled"
    STARTED = "STARTED", "Started"
    ENDED = "ENDED", "Ending reading recorded"
    COMPLETED = "COMPLETED", "Completed"
    COMPLETION_VERIFIED = "COMPLETION_VERIFIED", "Completion verified"
    COMPLETION_APPROVED = "COMPLETION_APPROVED", "Completion approved"
    COMPLETION_RETURNED = "COMPLETION_RETURNED", "Completion returned for correction"
    CLOSED = "CLOSED", "Trip closed"


class CargoCondition(models.TextChoices):
    DELIVERED_OK = "DELIVERED_OK", "Delivered in good condition"
    DELIVERED_DAMAGED = "DELIVERED_DAMAGED", "Delivered with damage"
    PARTIALLY_DELIVERED = "PARTIALLY_DELIVERED", "Partially delivered"
    REFUSED = "REFUSED", "Refused by receiver"

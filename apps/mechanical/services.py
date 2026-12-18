"""Mechanical issue and expense workflow.

Expense chain:  Driver submits  ->  Supervisor verifies  ->  Supervisor submits to Manager
                ->  Manager approves or rejects (ONLY the Manager; Admin is read-only).
The Supervisor may RETURN a not-yet-decided expense to the Driver for correction (never approves/rejects).
A rejected expense stays REJECTED for the record; the Driver may resubmit a corrected NEW version.
This is completely separate from trip approval.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.constants import Role
from apps.notifications.constants import EventType
from apps.notifications.service import notify, trip_operations_recipients, users_with_roles
from apps.trips.constants import COMPLETION_STATES, TripStatus
from apps.trips.exceptions import InvalidTransition
from apps.trips.models import Trip

from .models import (
    ExpenseApprovalHistory as History,
)
from .models import (
    ExpenseAttachment,
    IssueAttachment,
    MechanicalExpense,
    MechanicalIssue,
)

Expense = MechanicalExpense
ISSUE_OPEN_TRIP_STATUSES = (TripStatus.IN_PROGRESS,)
PAPERWORK_TRIP_STATUSES = (TripStatus.IN_PROGRESS, *COMPLETION_STATES)


def _name(user):
    return user.get_full_name() or user.username


def _money(amount):
    return f"Rs {amount:.2f}"


def _lock_trip(trip):
    return Trip.objects.select_for_update().select_related(
        "driver__user", "vehicle", "supervisor", "created_by"
    ).get(pk=trip.pk)


def _require_assigned_driver(trip, actor):
    if trip.driver_id is None or trip.driver.user_id != actor.pk:
        raise PermissionDenied("Only the Driver assigned to this trip can do this.")


def _require_trip_status(trip, allowed, what):
    if trip.status not in allowed:
        raise InvalidTransition(
            f"{what} is not possible while the trip is '{trip.get_status_display()}'."
        )


# ================================================================= issues
@transaction.atomic
def report_issue(trip, *, actor, photos=(), **fields):
    trip = _lock_trip(trip)
    _require_assigned_driver(trip, actor)
    _require_trip_status(trip, ISSUE_OPEN_TRIP_STATUSES, "Reporting a mechanical issue")
    issue = MechanicalIssue.objects.create(trip=trip, reported_by=actor, **fields)
    for photo in photos:
        IssueAttachment.objects.create(issue=issue, file=photo, original_filename=photo.name[:255])
    km = fields.get("odometer_km")
    if km is not None and km > trip.vehicle.current_odometer_km:
        trip.vehicle.current_odometer_km = km
        trip.vehicle.save(update_fields=["current_odometer_km", "updated_at"])
    notify(
        EventType.MECHANICAL_ISSUE_REPORTED, trip_operations_recipients(trip), related=issue, actor=actor,
        context={"trip_no": trip.trip_no, "driver_name": _name(actor),
                 "summary": f"{issue.get_category_display()} ({issue.get_severity_display()}): {issue.description[:120]}"},
        dedupe_key=f"issue-reported:{issue.pk}",
    )
    return issue


def _editable_issue(issue, actor):
    trip = _lock_trip(issue.trip)
    _require_assigned_driver(trip, actor)
    _require_trip_status(trip, PAPERWORK_TRIP_STATUSES, "Changing a mechanical issue")
    if issue.status == MechanicalIssue.Status.RESOLVED:
        raise InvalidTransition("This issue is already resolved and can no longer be changed.")
    return trip


@transaction.atomic
def update_issue(issue, *, actor, **fields):
    issue = MechanicalIssue.objects.select_for_update().get(pk=issue.pk)
    _editable_issue(issue, actor)
    for name, value in fields.items():
        setattr(issue, name, value)
    issue.save()
    return issue


@transaction.atomic
def resolve_issue(issue, *, actor, repair_details):
    issue = MechanicalIssue.objects.select_for_update().get(pk=issue.pk)
    _editable_issue(issue, actor)
    issue.repair_details = repair_details
    issue.status = MechanicalIssue.Status.RESOLVED
    issue.resolved_at = timezone.now()
    issue.save()
    return issue


@transaction.atomic
def add_issue_photos(issue, *, actor, photos):
    issue = MechanicalIssue.objects.select_for_update().get(pk=issue.pk)
    _editable_issue(issue, actor)
    if issue.photos.count() + len(photos) > 20:
        raise ValidationError({"photos": "An issue can hold at most 20 photos."})
    for photo in photos:
        IssueAttachment.objects.create(issue=issue, file=photo, original_filename=photo.name[:255])
    return issue


# ================================================================= expenses
def _history(expense, action, actor, reason=""):
    History.objects.create(
        expense=expense, action=action, status_after=expense.status, stage_after=expense.stage,
        actor=actor, reason=reason,
    )


def _attach(expense, kind, file):
    return ExpenseAttachment.objects.create(
        expense=expense, kind=kind, file=file, original_filename=file.name[:255]
    )


def _check_duplicate_bill(trip, bill_number, exclude_ids=()):
    if not bill_number:
        return
    clash = (
        Expense.objects.filter(trip=trip, bill_number__iexact=bill_number)
        .exclude(status__in=(Expense.Status.REJECTED, Expense.Status.RETURNED)).exclude(pk__in=exclude_ids)
    )
    if clash.exists():
        raise ValidationError({"bill_number": "An active expense with this bill number already exists on this trip."})


def _check_expense_date(trip, expense_date):
    today = timezone.localdate()
    if expense_date > today:
        raise ValidationError({"expense_date": "Cannot be in the future."})
    if trip.actual_start and expense_date < timezone.localtime(trip.actual_start).date():
        raise ValidationError({"expense_date": "Cannot be before the trip started."})


def _notify_submitted(expense, trip, actor, key):
    notify(
        EventType.EXPENSE_SUBMITTED, [trip.supervisor], related=expense, actor=actor,
        context={"trip_no": trip.trip_no, "driver_name": _name(actor), "amount": _money(expense.amount)},
        dedupe_key=key,
    )


@transaction.atomic
def submit_expense(issue, *, actor, bill, photos=(), **fields):
    trip = _lock_trip(issue.trip)
    _require_assigned_driver(trip, actor)
    _require_trip_status(trip, PAPERWORK_TRIP_STATUSES, "Submitting an expense")
    _check_expense_date(trip, fields["expense_date"])
    _check_duplicate_bill(trip, fields.get("bill_number", ""))
    expense = Expense.objects.create(issue=issue, trip=trip, submitted_by=actor, **fields)
    _attach(expense, ExpenseAttachment.Kind.BILL, bill)
    for photo in photos:
        _attach(expense, ExpenseAttachment.Kind.PHOTO, photo)
    _history(expense, History.Action.SUBMITTED, actor)
    _notify_submitted(expense, trip, actor, f"expense-submitted:{expense.pk}")
    return expense


@transaction.atomic
def add_expense_attachments(expense, *, actor, files, kind):
    expense = Expense.objects.select_for_update().get(pk=expense.pk)
    _require_assigned_driver(_lock_trip(expense.trip), actor)
    if expense.status != Expense.Status.PENDING or expense.stage != Expense.Stage.DRIVER_SUBMITTED:
        raise InvalidTransition("Files can only be added before the Supervisor verifies the expense.")
    for file in files:
        _attach(expense, kind, file)
    return expense


def _lock_expense(expense):
    return Expense.objects.select_for_update().select_related(
        "trip__supervisor", "trip__created_by", "trip__driver__user", "submitted_by"
    ).get(pk=expense.pk)


def _require_pending_stage(expense, stage, verb):
    if expense.status != Expense.Status.PENDING or expense.stage != stage:
        raise InvalidTransition(
            f"Cannot {verb}: the expense is {expense.get_status_display()} / {expense.get_stage_display()}."
        )


@transaction.atomic
def verify_expense(expense, *, actor, remarks=""):
    expense = _lock_expense(expense)
    if expense.trip.supervisor_id != actor.pk:
        raise PermissionDenied("Only the Supervisor assigned to this trip can verify its expenses.")
    _require_pending_stage(expense, Expense.Stage.DRIVER_SUBMITTED, "verify")
    if not expense.attachments.filter(kind=ExpenseAttachment.Kind.BILL).exists():
        raise ValidationError({"bill": "A bill must be attached before the expense can be verified."})
    expense.stage = Expense.Stage.SUPERVISOR_VERIFIED
    expense.verified_by = actor
    expense.verified_at = timezone.now()
    expense.verification_remarks = remarks
    expense.save()
    _history(expense, History.Action.VERIFIED, actor, remarks)
    return expense


@transaction.atomic
def submit_to_manager(expense, *, actor, remarks=""):
    expense = _lock_expense(expense)
    if expense.trip.supervisor_id != actor.pk:
        raise PermissionDenied("Only the Supervisor assigned to this trip can submit its expenses.")
    _require_pending_stage(expense, Expense.Stage.SUPERVISOR_VERIFIED, "submit to manager")
    expense.stage = Expense.Stage.SUBMITTED_TO_MANAGER
    expense.submitted_to_manager_at = timezone.now()
    expense.save()
    _history(expense, History.Action.SUBMITTED_TO_MANAGER, actor, remarks)
    notify(
        EventType.EXPENSE_SUBMITTED_TO_MANAGER, users_with_roles(Role.MANAGER), related=expense, actor=actor,
        context={"trip_no": expense.trip.trip_no, "actor_name": _name(actor), "amount": _money(expense.amount)},
        dedupe_key=f"expense-to-manager:{expense.pk}",
    )
    return expense


def _decide(expense, actor, status, action, text, event, extra=None):
    if actor.role != Role.MANAGER:  # defence in depth: the view already restricts this to Managers
        raise PermissionDenied("Only a Manager can approve or reject mechanical expenses.")
    _require_pending_stage(expense, Expense.Stage.SUBMITTED_TO_MANAGER, "decide on")
    expense.status = status
    expense.decided_by = actor
    expense.decided_at = timezone.now()
    expense.decision_remarks = text
    expense.save()
    _history(expense, action, actor, text)
    notify(
        event, [expense.submitted_by, expense.trip.supervisor], related=expense, actor=actor,
        context={"trip_no": expense.trip.trip_no, "amount": _money(expense.amount), **(extra or {})},
        dedupe_key=f"expense-decision:{expense.pk}",
    )
    return expense


@transaction.atomic
def return_expense_to_driver(expense, *, actor, reason):
    """Supervisor sends a not-yet-decided expense back to the Driver. Not a decision: Manager-only approve/reject
    is unchanged. The Driver then resubmits a corrected new version."""
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError({"reason": "A reason of at least 5 characters is required to return an expense."})
    expense = _lock_expense(expense)
    if actor.role != Role.SUPERVISOR or expense.trip.supervisor_id != actor.pk:
        raise PermissionDenied("Only the Supervisor assigned to this trip can return its expenses to the driver.")
    if expense.status != Expense.Status.PENDING or expense.stage == Expense.Stage.SUBMITTED_TO_MANAGER:
        raise InvalidTransition(
            f"Cannot return: the expense is {expense.get_status_display()} / {expense.get_stage_display()}."
        )
    expense.status = Expense.Status.RETURNED
    expense.decision_remarks = reason
    expense.save()
    _history(expense, History.Action.RETURNED_TO_DRIVER, actor, reason)
    notify(
        EventType.EXPENSE_RETURNED, [expense.submitted_by], related=expense, actor=actor,
        context={"trip_no": expense.trip.trip_no, "amount": _money(expense.amount), "reason": reason},
        dedupe_key=f"expense-returned:{expense.pk}",
    )
    return expense


@transaction.atomic
def approve_expense(expense, *, actor, remarks=""):
    expense = _lock_expense(expense)
    return _decide(expense, actor, Expense.Status.APPROVED, History.Action.APPROVED, remarks,
                   EventType.EXPENSE_APPROVED)


@transaction.atomic
def reject_expense(expense, *, actor, reason):
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError({"reason": "A rejection reason of at least 5 characters is required."})
    expense = _lock_expense(expense)
    return _decide(expense, actor, Expense.Status.REJECTED, History.Action.REJECTED, reason,
                   EventType.EXPENSE_REJECTED, {"reason": reason})


@transaction.atomic
def resubmit_expense(expense, *, actor, bill=None, photos=(), **changes):
    """Driver corrects a REJECTED expense: a new PENDING version is created, the old one stays on record."""
    old = _lock_expense(expense)
    trip = _lock_trip(old.trip)
    _require_assigned_driver(trip, actor)
    _require_trip_status(trip, PAPERWORK_TRIP_STATUSES, "Resubmitting an expense")
    if old.status not in (Expense.Status.REJECTED, Expense.Status.RETURNED):
        raise InvalidTransition("Only a rejected or returned expense can be resubmitted.")
    if old.revisions.exists():
        raise InvalidTransition("This expense has already been resubmitted; work on the newer version.")
    values = {
        "mechanic": old.mechanic, "mechanic_name": old.mechanic_name, "repair_details": old.repair_details,
        "amount": old.amount, "expense_date": old.expense_date, "bill_number": old.bill_number,
    }
    values.update(changes)
    _check_expense_date(trip, values["expense_date"])
    _check_duplicate_bill(trip, values["bill_number"], exclude_ids=[old.pk])
    new = Expense.objects.create(
        issue=old.issue, trip=old.trip, submitted_by=actor, previous=old, version=old.version + 1, **values
    )
    if bill is not None:
        _attach(new, ExpenseAttachment.Kind.BILL, bill)
        carry = old.attachments.filter(kind=ExpenseAttachment.Kind.PHOTO)
    else:  # keep the earlier bill and photos
        carry = old.attachments.all()
    for attachment in carry:
        ExpenseAttachment.objects.create(
            expense=new, kind=attachment.kind, file=attachment.file.name,
            original_filename=attachment.original_filename,
        )
    for photo in photos:
        _attach(new, ExpenseAttachment.Kind.PHOTO, photo)
    _history(new, History.Action.RESUBMITTED, actor, f"Resubmission of expense {old.pk} (version {new.version})")
    _notify_submitted(new, trip, actor, f"expense-submitted:{new.pk}")
    return new

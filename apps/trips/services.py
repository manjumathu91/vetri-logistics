"""Trip workflow. Every state change lives here, runs in one transaction, locks the trip row and
writes a TripApprovalHistory entry. Views and serializers never change a trip's status directly.

Workflow:
  CREATED -> ASSIGNED_TO_SUPERVISOR -> SUBMITTED_TO_MANAGER -> MANAGER_APPROVED -> ADMIN_APPROVED
          -> IN_PROGRESS (driver starts; ONLY possible from ADMIN_APPROVED) -> COMPLETED (driver's report)
  Post-trip: COMPLETED -> COMPLETION_SUBMITTED (Supervisor verifies) -> COMPLETION_APPROVED (Manager)
          -> CLOSED (Admin). Manager or Admin may return it: COMPLETION_RETURNED -> Supervisor re-verifies.
  Submit gate: the Supervisor cannot submit unless the vehicle has a PASSED inspection no older than
  TRIP_INSPECTION_VALID_DAYS (default 7); it is re-checked at every approval step.
  Manager "Request correction" -> MANAGER_CORRECTION: the trip returns to the Supervisor, who corrects it,
  re-verifies and resubmits. Manager "Reject" -> MANAGER_REJECTED is FINAL. Admin rejection -> ADMIN_REJECTED
  returns to the Supervisor as before. A reason is mandatory and stored for each of these.
"""
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.constants import Role
from apps.drivers.models import DriverProfile
from apps.notifications.constants import EventType
from apps.notifications.service import notify, trip_start_recipients, users_with_roles

from . import checks
from .constants import (
    CANCELLABLE,
    COMPLETION_SUPERVISOR_STAGE,
    MANAGER_EDITABLE,
    SUPERVISOR_STAGE,
    HistoryAction,
    HistoryStage,
    TripStatus,
)
from .exceptions import InvalidTransition
from .models import Trip, TripApprovalHistory, TripCompletionReport, TripCompletionVerification, TripVerification

S = TripStatus


# ----------------------------------------------------------------- helpers
def _name(user):
    return user.get_full_name() or user.username


def _lock(trip):
    return (
        Trip.objects.select_for_update()
        .select_related("created_by", "supervisor", "driver__user", "vehicle")
        .get(pk=trip.pk)
    )


def _require_status(trip, allowed, verb):
    if trip.status not in allowed:
        raise InvalidTransition(f"Cannot {verb}: the trip is '{trip.get_status_display()}'.")


def _require_assigned_supervisor(trip, actor):
    if trip.supervisor_id != actor.pk:
        raise PermissionDenied("Only the Supervisor assigned to this trip can do this.")


def _require_assigned_driver(trip, actor):
    if trip.driver_id is None or trip.driver.user_id != actor.pk:
        raise PermissionDenied("Only the Driver assigned to this trip can do this.")


def _record(trip, *, stage, action, actor, from_status, reason=""):
    return TripApprovalHistory.objects.create(
        trip=trip, round_no=trip.round_no, stage=stage, action=action, actor=actor,
        from_status=from_status, to_status=trip.status, reason=reason,
    )


def _invalidate_verifications(trip):
    trip.verifications.filter(is_current=True).update(is_current=False)


def _alert(event, recipients, trip, actor, key, **extra):
    notify(
        event, recipients, related=trip, actor=actor,
        context={"trip_no": trip.trip_no, "actor_name": _name(actor), **extra},
        dedupe_key=f"{key}:{trip.pk}:{trip.round_no}",
    )


def _unique_trip_no():
    return f"TMP-{uuid.uuid4().hex[:24]}"


# ----------------------------------------------------------------- manager: create / edit / assign
@transaction.atomic
def create_trip(*, actor, supervisor=None, **fields):
    trip = Trip.objects.create(created_by=actor, trip_no=_unique_trip_no(), **fields)
    trip.trip_no = f"TRP-{timezone.localdate():%Y}-{trip.pk:05d}"
    trip.save(update_fields=["trip_no"])
    _record(trip, stage=HistoryStage.MANAGER, action=HistoryAction.CREATED, actor=actor,
            from_status=S.CREATED)
    if supervisor is not None:
        return assign_supervisor(trip, supervisor, actor)
    return trip


@transaction.atomic
def update_trip(trip, *, actor, **fields):
    trip = _lock(trip)
    _require_status(trip, MANAGER_EDITABLE, "edit trip details")
    changed = [name for name, value in fields.items() if getattr(trip, name) != value]
    for name in changed:
        setattr(trip, name, fields[name])
    if changed:
        trip.save()
        _invalidate_verifications(trip)
        _record(trip, stage=HistoryStage.MANAGER, action=HistoryAction.UPDATED, actor=actor,
                from_status=trip.status, reason="Changed: " + ", ".join(sorted(changed)))
    return trip


@transaction.atomic
def assign_supervisor(trip, supervisor, actor):
    trip = _lock(trip)
    _require_status(trip, MANAGER_EDITABLE, "assign a supervisor")
    if supervisor.role != Role.SUPERVISOR or not supervisor.is_active:
        raise ValidationError({"supervisor": "Must be an active user with the Supervisor role."})
    previous_status = trip.status
    if trip.supervisor_id != supervisor.pk:
        _invalidate_verifications(trip)
    trip.supervisor = supervisor
    trip.supervisor_assigned_at = timezone.now()
    trip.status = S.ASSIGNED_TO_SUPERVISOR
    trip.save()
    _record(trip, stage=HistoryStage.MANAGER, action=HistoryAction.SUPERVISOR_ASSIGNED, actor=actor,
            from_status=previous_status, reason=f"Assigned to {_name(supervisor)}")
    _alert(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [supervisor], trip, actor, f"trip-sup:{supervisor.pk}")
    return trip


# ----------------------------------------------------------------- supervisor: driver, verify, submit
@transaction.atomic
def assign_driver(trip, driver, actor):
    trip = _lock(trip)
    _require_status(trip, SUPERVISOR_STAGE, "assign a driver")
    _require_assigned_supervisor(trip, actor)
    if driver.status != DriverProfile.Status.ACTIVE or not driver.user.is_active:
        raise ValidationError({"driver": "Driver must be active."})
    if trip.driver_id != driver.pk:
        _invalidate_verifications(trip)
    trip.driver = driver
    trip.save()
    _record(trip, stage=HistoryStage.SUPERVISOR, action=HistoryAction.DRIVER_ASSIGNED, actor=actor,
            from_status=trip.status, reason=f"Driver {driver.employee_code} - {_name(driver.user)}")
    # The Driver is told about the trip ONLY after the Admin's final approval (see admin_approve), never here.
    return trip


def get_checks(trip):
    return checks.run_checks(trip)


@transaction.atomic
def verify_trip(trip, *, actor, trip_details_ok, driver_ok, vehicle_ok, documents_ok, inspection_ok=False, remarks=""):
    """Record the Supervisor's checklist. An area may only be marked OK when the system's own
    checks find no problem there; failing items may be recorded as not OK with remarks."""
    trip = _lock(trip)
    _require_status(trip, SUPERVISOR_STAGE, "verify")
    _require_assigned_supervisor(trip, actor)
    results = checks.run_checks(trip)
    claimed = {"trip_details": trip_details_ok, "driver": driver_ok,
               "vehicle": vehicle_ok, "documents": documents_ok, "inspection": inspection_ok}
    errors = {f"{area}_ok": results[area] for area, ok in claimed.items() if ok and results[area]}
    if errors:
        raise ValidationError(errors)
    _invalidate_verifications(trip)
    verification = TripVerification.objects.create(
        trip=trip, round_no=trip.round_no, verified_by=actor, trip_details_ok=trip_details_ok,
        driver_ok=driver_ok, vehicle_ok=vehicle_ok, documents_ok=documents_ok, inspection_ok=inspection_ok,
        remarks=remarks, system_checks=results,
    )
    outcome = "passed" if verification.is_passed else "NOT passed"
    _record(trip, stage=HistoryStage.SUPERVISOR, action=HistoryAction.VERIFIED, actor=actor,
            from_status=trip.status, reason=f"Verification {outcome}. {remarks}".strip())
    return verification


@transaction.atomic
def submit_to_manager(trip, *, actor, remarks=""):
    trip = _lock(trip)
    _require_status(trip, SUPERVISOR_STAGE, "submit to manager")
    _require_assigned_supervisor(trip, actor)
    if trip.driver_id is None:
        raise ValidationError({"driver": "Assign a driver before submitting."})
    verification = trip.verifications.filter(is_current=True).first()
    if verification is None or not verification.is_passed:
        raise ValidationError({"verification": "A passed, up-to-date verification is required before submitting."})
    results = checks.run_checks(trip)
    if not checks.all_clear(results):
        raise ValidationError({"verification": "Checks no longer pass; verify the trip again.", **results})
    previous = trip.status
    trip.status = S.SUBMITTED_TO_MANAGER
    trip.submitted_at = timezone.now()
    trip.save()
    _record(trip, stage=HistoryStage.SUPERVISOR, action=HistoryAction.SUBMITTED, actor=actor,
            from_status=previous, reason=remarks)
    _alert(EventType.TRIP_SUBMITTED_TO_MANAGER, users_with_roles(Role.MANAGER), trip, actor, "trip-submit")
    return trip


def _revalidate(trip, decision):
    """Driver/vehicle availability, licence, document and conflict checks are repeated at every approval step:
    the situation may have changed since the Supervisor verified the trip (another trip approved, licence expired,
    vehicle sent for repair...). Nothing is approved on stale checks."""
    results = checks.run_checks(trip)
    if not checks.all_clear(results):
        raise ValidationError({"checks": f"Cannot {decision}: the driver/vehicle checks no longer pass. "
                                         "Return the trip to the Supervisor for correction.", **results})


# ----------------------------------------------------------------- manager decision (stage 1)
@transaction.atomic
def manager_approve(trip, *, actor, remarks=""):
    trip = _lock(trip)
    _require_status(trip, (S.SUBMITTED_TO_MANAGER,), "approve")
    _revalidate(trip, "approve")
    trip.status = S.MANAGER_APPROVED
    trip.manager_decided_at = timezone.now()
    trip.save()
    _record(trip, stage=HistoryStage.MANAGER, action=HistoryAction.APPROVED, actor=actor,
            from_status=S.SUBMITTED_TO_MANAGER, reason=remarks)
    _alert(EventType.TRIP_MANAGER_APPROVED, users_with_roles(Role.ADMIN), trip, actor, "trip-mgr-approve")
    return trip


@transaction.atomic
def manager_reject(trip, *, actor, reason):
    """FINAL rejection by the Manager (mandatory reason). The trip is not corrected or resubmitted; the Manager can
    cancel or create a new trip. To send the trip back for fixes use `manager_request_correction`."""
    trip = _lock(trip)
    _require_status(trip, (S.SUBMITTED_TO_MANAGER,), "reject")
    reason = _require_reason(reason, "A rejection reason of at least 5 characters is required.")
    trip.status = S.MANAGER_REJECTED
    trip.manager_decided_at = timezone.now()
    trip.save()
    _record(trip, stage=HistoryStage.MANAGER, action=HistoryAction.REJECTED, actor=actor,
            from_status=S.SUBMITTED_TO_MANAGER, reason=reason)
    _alert(EventType.TRIP_MANAGER_REJECTED, [trip.supervisor, trip.created_by, *users_with_roles(Role.ADMIN)], trip,
           actor, "trip-mgr-reject", reason=reason)
    return trip


@transaction.atomic
def manager_request_correction(trip, *, actor, reason):
    """The Manager sends the trip back to the Supervisor to fix and resubmit (mandatory reason)."""
    trip = _lock(trip)
    _require_status(trip, (S.SUBMITTED_TO_MANAGER,), "request a correction")
    reason = _require_reason(reason, "A reason of at least 5 characters is required.")
    previous = trip.status
    trip.status = S.MANAGER_CORRECTION
    trip.manager_decided_at = timezone.now()
    trip.save()
    _record(trip, stage=HistoryStage.MANAGER, action=HistoryAction.CORRECTION_REQUESTED, actor=actor,
            from_status=previous, reason=reason)
    _alert(EventType.TRIP_MANAGER_CORRECTION, [trip.supervisor, trip.created_by], trip, actor, "trip-mgr-correction",
           reason=reason)
    _invalidate_verifications(trip)  # old verification is void; a new round starts
    trip.round_no += 1
    trip.save(update_fields=["round_no", "updated_at"])
    return trip


def _require_reason(reason, message):
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError({"reason": message})
    return reason


# ----------------------------------------------------------------- admin decision (stage 2, final)
@transaction.atomic
def admin_approve(trip, *, actor, remarks=""):
    trip = _lock(trip)
    _require_status(trip, (S.MANAGER_APPROVED,), "give final approval")
    _revalidate(trip, "give final approval")
    trip.status = S.ADMIN_APPROVED
    trip.admin_decided_at = timezone.now()
    trip.save()
    _record(trip, stage=HistoryStage.ADMIN, action=HistoryAction.APPROVED, actor=actor,
            from_status=S.MANAGER_APPROVED, reason=remarks)
    _alert(EventType.TRIP_ADMIN_APPROVED, [trip.supervisor, trip.created_by], trip, actor, "trip-admin-approve")
    if trip.driver:  # the one and only trip-assignment notification the Driver receives, retried/deduplicated by key
        _alert(EventType.DRIVER_ASSIGNED, [trip.driver.user], trip, actor, f"trip-driver:{trip.driver_id}")
    return trip


@transaction.atomic
def admin_reject(trip, *, actor, reason):
    trip = _lock(trip)
    _require_status(trip, (S.MANAGER_APPROVED,), "reject at final approval")
    return _reject(trip, actor, reason, HistoryStage.ADMIN, S.ADMIN_REJECTED, "admin_decided_at",
                   EventType.TRIP_ADMIN_REJECTED, "trip-admin-reject")


def _reject(trip, actor, reason, stage, new_status, decided_field, event, key):
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError({"reason": "A rejection reason of at least 5 characters is required."})
    previous = trip.status
    notify_round_key = f"{key}"
    trip.status = new_status
    setattr(trip, decided_field, timezone.now())
    trip.save()
    _record(trip, stage=stage, action=HistoryAction.REJECTED, actor=actor, from_status=previous,
            reason=reason)
    recipients = [trip.supervisor, trip.created_by]
    _alert(event, recipients, trip, actor, notify_round_key, reason=reason)
    # The trip goes back to the Supervisor for correction: new round, old verification void.
    _invalidate_verifications(trip)
    trip.round_no += 1
    trip.save(update_fields=["round_no", "updated_at"])
    return trip


# ----------------------------------------------------------------- cancel
@transaction.atomic
def cancel_trip(trip, *, actor, reason):
    trip = _lock(trip)
    _require_status(trip, CANCELLABLE, "cancel")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError({"reason": "A cancellation reason of at least 5 characters is required."})
    previous = trip.status
    trip.status = S.CANCELLED
    trip.save()
    stage = HistoryStage.ADMIN if actor.role == Role.ADMIN else HistoryStage.MANAGER
    _record(trip, stage=stage, action=HistoryAction.CANCELLED, actor=actor, from_status=previous,
            reason=reason)
    recipients = [trip.supervisor, trip.driver.user if trip.driver else None, trip.created_by]
    _alert(EventType.TRIP_CANCELLED, recipients, trip, actor, "trip-cancel", reason=reason)
    return trip


# ----------------------------------------------------------------- driver: start (guarded)
@transaction.atomic
def start_trip(trip, *, actor, start_odometer_km):
    """Start guard: only the assigned driver, only from ADMIN_APPROVED."""
    trip = _lock(trip)
    if trip.driver_id is None or trip.driver.user_id != actor.pk:
        raise PermissionDenied("Only the Driver assigned to this trip can start it.")
    if trip.status != S.ADMIN_APPROVED:
        if trip.status in (S.SUBMITTED_TO_MANAGER, S.MANAGER_APPROVED):
            raise InvalidTransition(
                "The trip cannot be started until the Admin gives final approval "
                f"(current status: '{trip.get_status_display()}')."
            )
        raise InvalidTransition(f"Cannot start: the trip is '{trip.get_status_display()}'.")

    driver, vehicle = trip.driver, trip.vehicle
    problems = {}
    if driver.status != DriverProfile.Status.ACTIVE:
        problems["driver"] = "Driver is not active."
    elif driver.license_expiry < timezone.localdate():
        problems["driver"] = "Driving licence has expired."
    if vehicle.status != vehicle.Status.ACTIVE:
        problems["vehicle"] = f"Vehicle is not available (status {vehicle.get_status_display()})."
    if start_odometer_km < vehicle.current_odometer_km:
        problems["start_odometer_km"] = (
            f"Cannot be lower than the vehicle's recorded odometer ({vehicle.current_odometer_km} km)."
        )
    busy = Trip.objects.exclude(pk=trip.pk).filter(status=S.IN_PROGRESS)
    if busy.filter(driver=driver).exists():
        problems["driver"] = "Driver is already on another trip in progress."
    if busy.filter(vehicle=vehicle).exists():
        problems["vehicle"] = "Vehicle is already on another trip in progress."
    if problems:
        raise ValidationError(problems)

    trip.status = S.IN_PROGRESS
    trip.start_odometer_km = start_odometer_km
    trip.actual_start = timezone.now()
    trip.save()
    vehicle.current_odometer_km = start_odometer_km
    vehicle.save(update_fields=["current_odometer_km", "updated_at"])
    _record(trip, stage=HistoryStage.DRIVER, action=HistoryAction.STARTED, actor=actor,
            from_status=S.ADMIN_APPROVED, reason=f"Starting odometer {start_odometer_km} km")
    _alert(EventType.TRIP_STARTED, trip_start_recipients(trip), trip, actor, "trip-start",
           driver_name=_name(driver.user))
    return trip


# ----------------------------------------------------------------- driver: end and complete (Phase 5)
@transaction.atomic
def end_trip(trip, *, actor, end_odometer_km):
    """Record the ending kilometre reading and arrival time. The trip stays IN_PROGRESS until the
    Driver files the completion report."""
    trip = _lock(trip)
    _require_assigned_driver(trip, actor)
    _require_status(trip, (S.IN_PROGRESS,), "record the ending reading")
    if trip.actual_end is not None:
        raise InvalidTransition("The ending reading was already recorded; file the completion report.")
    vehicle = trip.vehicle
    floor = max(trip.start_odometer_km or 0, vehicle.current_odometer_km)
    if end_odometer_km < floor:
        raise ValidationError({"end_odometer_km": f"Cannot be lower than the last recorded reading ({floor} km)."})
    trip.end_odometer_km = end_odometer_km
    trip.actual_end = timezone.now()
    trip.save()
    vehicle.current_odometer_km = end_odometer_km
    vehicle.save(update_fields=["current_odometer_km", "updated_at"])
    _record(trip, stage=HistoryStage.DRIVER, action=HistoryAction.ENDED, actor=actor,
            from_status=S.IN_PROGRESS,
            reason=f"Ending odometer {end_odometer_km} km ({trip.distance_travelled_km} km travelled)")
    return trip


@transaction.atomic
def complete_trip(trip, *, actor, summary, cargo_condition, receiver_name, receiver_phone="",
                  delivered_at=None, delivery_notes="", delay_reason=""):
    """File the final completion report and mark the trip COMPLETED."""
    trip = _lock(trip)
    _require_assigned_driver(trip, actor)
    _require_status(trip, (S.IN_PROGRESS,), "complete")
    if trip.actual_end is None:
        raise InvalidTransition("Record the ending kilometre reading (end) before completing the trip.")
    now = timezone.now()
    delivered_at = delivered_at or now
    if delivered_at < trip.actual_start:
        raise ValidationError({"delivered_at": "Cannot be before the trip started."})
    if delivered_at > now + timedelta(minutes=5):
        raise ValidationError({"delivered_at": "Cannot be in the future."})
    summary, receiver_name = summary.strip(), receiver_name.strip()
    if not summary or not receiver_name:
        raise ValidationError({"summary" if not summary else "receiver_name": "This field may not be blank."})
    TripCompletionReport.objects.create(
        trip=trip, submitted_by=actor, delivered_at=delivered_at, cargo_condition=cargo_condition,
        receiver_name=receiver_name, receiver_phone=receiver_phone, summary=summary,
        delivery_notes=delivery_notes, delay_reason=delay_reason,
    )
    trip.status = S.COMPLETED
    trip.completed_at = now
    trip.save()
    _record(trip, stage=HistoryStage.DRIVER, action=HistoryAction.COMPLETED, actor=actor,
            from_status=S.IN_PROGRESS, reason=f"Cargo: {cargo_condition}. {summary[:200]}")
    _alert(EventType.TRIP_COMPLETED, [trip.supervisor, trip.created_by, *users_with_roles(Role.ADMIN)], trip, actor, "trip-complete",
           driver_name=_name(trip.driver.user))
    return trip


# ----------------------------------------------------------------- post-trip completion workflow (steps 8-10)
def _completion_alert(event, recipients, trip, actor, key, **extra):
    """Completion alerts are keyed per completion round so a returned-and-resubmitted completion notifies again."""
    _alert(event, recipients, trip, actor, f"{key}-{trip.completion_round}", **extra)


@transaction.atomic
def verify_completion(trip, *, actor, information_ok, cargo_ok, attachments_ok, remarks=""):
    """Step 8: the assigned Supervisor checks the Driver's completion information and submits it to the Manager.
    All three checks must pass; a failed check cannot be submitted (the Supervisor resolves it with the Driver
    first, or returns nothing: the trip simply stays with the Supervisor)."""
    trip = _lock(trip)
    _require_assigned_supervisor(trip, actor)
    _require_status(trip, COMPLETION_SUPERVISOR_STAGE, "verify the completion")
    remarks = (remarks or "").strip()
    if not (information_ok and cargo_ok and attachments_ok):
        if len(remarks) < 5:
            raise ValidationError({"remarks": "Explain what failed (at least 5 characters)."})
        raise ValidationError({"detail": "A completion with a failed check cannot be submitted to the Manager. "
                                         "Resolve the problem first."})
    trip.completion_verifications.filter(is_current=True).update(is_current=False)
    TripCompletionVerification.objects.create(
        trip=trip, completion_round=trip.completion_round, verified_by=actor, information_ok=True,
        cargo_ok=True, attachments_ok=True, remarks=remarks,
    )
    previous = trip.status
    trip.status = S.COMPLETION_SUBMITTED
    trip.save()
    _record(trip, stage=HistoryStage.SUPERVISOR, action=HistoryAction.COMPLETION_VERIFIED, actor=actor,
            from_status=previous, reason=remarks)
    _completion_alert(EventType.COMPLETION_SUBMITTED, users_with_roles(Role.MANAGER), trip, actor, "comp-submit")
    return trip


def _return_completion(trip, actor, reason, stage, key, extra_recipients=()):
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError({"reason": "A reason of at least 5 characters is required."})
    previous = trip.status
    trip.completion_verifications.filter(is_current=True).update(is_current=False)
    trip.status = S.COMPLETION_RETURNED
    trip.save()
    _record(trip, stage=stage, action=HistoryAction.COMPLETION_RETURNED, actor=actor, from_status=previous,
            reason=reason)
    _completion_alert(EventType.COMPLETION_RETURNED, [trip.supervisor, *extra_recipients], trip, actor, key,
                      reason=reason)
    trip.completion_round += 1  # the next submission is a new round (fresh notifications)
    trip.save(update_fields=["completion_round", "updated_at"])
    return trip


@transaction.atomic
def manager_approve_completion(trip, *, actor, remarks=""):
    """Step 9: the Manager reviews the verified completion and forwards it to the Admin for closure."""
    trip = _lock(trip)
    _require_status(trip, (S.COMPLETION_SUBMITTED,), "approve the completion")
    trip.status = S.COMPLETION_APPROVED
    trip.save()
    _record(trip, stage=HistoryStage.MANAGER, action=HistoryAction.COMPLETION_APPROVED, actor=actor,
            from_status=S.COMPLETION_SUBMITTED, reason=remarks)
    _completion_alert(EventType.COMPLETION_APPROVED, users_with_roles(Role.ADMIN), trip, actor, "comp-approve")
    return trip


@transaction.atomic
def manager_return_completion(trip, *, actor, reason):
    trip = _lock(trip)
    _require_status(trip, (S.COMPLETION_SUBMITTED,), "return the completion")
    return _return_completion(trip, actor, reason, HistoryStage.MANAGER, "comp-mgr-return")


@transaction.atomic
def admin_close_trip(trip, *, actor, remarks=""):
    """Step 10: the Admin's final closure. A closed trip is final; nothing changes it afterwards."""
    trip = _lock(trip)
    _require_status(trip, (S.COMPLETION_APPROVED,), "close the trip")
    trip.status = S.CLOSED
    trip.closed_at = timezone.now()
    trip.save()
    _record(trip, stage=HistoryStage.ADMIN, action=HistoryAction.CLOSED, actor=actor,
            from_status=S.COMPLETION_APPROVED, reason=remarks)
    _completion_alert(EventType.TRIP_CLOSED, [trip.supervisor, trip.created_by], trip, actor, "comp-close")
    return trip


@transaction.atomic
def admin_return_completion(trip, *, actor, reason):
    trip = _lock(trip)
    _require_status(trip, (S.COMPLETION_APPROVED,), "return the completion")
    return _return_completion(trip, actor, reason, HistoryStage.ADMIN, "comp-admin-return",
                              extra_recipients=(trip.created_by,))

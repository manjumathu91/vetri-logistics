"""SOS workflow. INTERNAL alerting only: nothing here contacts the police or any external service.

raise  ->  OPEN  ->  acknowledge  ->  ACKNOWLEDGED  ->  resolve  ->  RESOLVED
(resolving an OPEN alert is allowed and records the resolver as the acknowledger too).
Everything that happens is appended to SOSAction (the action-taken history).
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.constants import Role
from apps.notifications.constants import EventType
from apps.notifications.service import notify, users_with_roles
from apps.trips.constants import TripStatus
from apps.trips.exceptions import InvalidTransition
from apps.trips.models import Trip

from .models import STAFF_ACTION_TYPES, SOSAction, SOSAlert

Action = SOSAction.ActionType
Status = SOSAlert.Status
NO_TRIP = "(none)"


def _name(user):
    return user.get_full_name() or user.username


def _driver_name(alert):
    return _name(alert.raised_by)


def alert_recipients(alert):
    """Every Manager and Admin, plus the trip's Supervisor (all Supervisors if the SOS has no trip)."""
    if alert.trip_id and alert.trip.supervisor_id:
        supervisors = [alert.trip.supervisor]
    else:
        supervisors = users_with_roles(Role.SUPERVISOR)
    return users_with_roles(Role.MANAGER) + users_with_roles(Role.ADMIN) + supervisors


def _lock(alert):
    return SOSAlert.objects.select_for_update().select_related(
        "raised_by", "trip__supervisor", "driver"
    ).get(pk=alert.pk)


def _record(alert, action_type, actor, description=""):
    return SOSAction.objects.create(alert=alert, action_type=action_type, actor=actor, description=description)


def _require_handler(alert, actor):
    if actor.role in (Role.ADMIN, Role.MANAGER):
        return
    if actor.role == Role.SUPERVISOR and (alert.trip_id is None or alert.trip.supervisor_id == actor.pk):
        return
    raise PermissionDenied("You are not allowed to handle this SOS.")


# ----------------------------------------------------------------- raise
@transaction.atomic
def raise_sos(*, actor, category, description, location_text, trip=None, contact_phone="",
              vehicle_registration=""):
    """Returns (alert, created). A repeat of the same category by the same driver inside the duplicate
    window (and still unresolved) returns the existing alert and alerts nobody again."""
    window = settings.SOS_DUPLICATE_WINDOW_SECONDS
    if window > 0:
        cutoff = timezone.now() - timedelta(seconds=window)
        existing = (
            SOSAlert.objects.filter(raised_by=actor, category=category, created_at__gte=cutoff)
            .exclude(status=Status.RESOLVED).select_related("trip", "driver", "raised_by").first()
        )
        if existing is not None:
            return existing, False

    if trip is None:  # attach the driver's running trip automatically
        trip = (
            Trip.objects.filter(driver__user=actor, status=TripStatus.IN_PROGRESS)
            .select_related("supervisor", "vehicle").order_by("-actual_start").first()
        )
    profile = getattr(actor, "driver_profile", None)
    alert = SOSAlert.objects.create(
        raised_by=actor, driver=profile, trip=trip, category=category, description=description,
        location_text=location_text, contact_phone=contact_phone or actor.phone,
        vehicle_reference=vehicle_registration or "",
    )
    _record(alert, Action.RAISED, actor, f"{alert.get_category_display()} at {location_text}")
    notify(
        EventType.SOS_CREATED, alert_recipients(alert), related=alert, actor=actor,
        context={
            "category": alert.get_category_display(), "driver_name": _name(actor),
            "trip_no": trip.trip_no if trip else NO_TRIP,
            "description": f"Location: {location_text}."
                           + (f" Vehicle: {alert.vehicle_reference}." if alert.vehicle_reference else "")
                           + f" {description}",
        },
        dedupe_key=f"sos-created:{alert.pk}",
    )
    return alert, True


# ----------------------------------------------------------------- acknowledge / resolve
def _notify_progress(event, alert, actor, key, **extra):
    recipients = [alert.raised_by, *alert_recipients(alert)]
    notify(
        event, recipients, related=alert, actor=actor,
        context={"driver_name": _driver_name(alert), "actor_name": _name(actor), **extra},
        dedupe_key=f"{key}:{alert.pk}",
    )


@transaction.atomic
def acknowledge(alert, *, actor, note=""):
    alert = _lock(alert)
    _require_handler(alert, actor)
    if alert.status == Status.ACKNOWLEDGED:
        raise InvalidTransition(f"Already acknowledged by {_name(alert.acknowledged_by)}.")
    if alert.status != Status.OPEN:
        raise InvalidTransition("This SOS is already resolved.")
    alert.status = Status.ACKNOWLEDGED
    alert.acknowledged_by = actor
    alert.acknowledged_at = timezone.now()
    alert.save()
    _record(alert, Action.ACKNOWLEDGED, actor, note)
    _notify_progress(EventType.SOS_ACKNOWLEDGED, alert, actor, "sos-ack")
    return alert


@transaction.atomic
def resolve(alert, *, actor, resolution_summary):
    alert = _lock(alert)
    _require_handler(alert, actor)
    if alert.status == Status.RESOLVED:
        raise InvalidTransition("This SOS is already resolved.")
    summary = (resolution_summary or "").strip()
    if len(summary) < 5:
        raise ValidationError({"resolution_summary": "Describe how the emergency was resolved (5+ characters)."})
    now = timezone.now()
    if alert.status == Status.OPEN:  # resolved without a separate acknowledgement
        alert.acknowledged_by, alert.acknowledged_at = actor, now
    alert.status = Status.RESOLVED
    alert.resolved_by = actor
    alert.resolved_at = now
    alert.resolution_summary = summary
    alert.save()
    _record(alert, Action.RESOLVED, actor, summary)
    _notify_progress(EventType.SOS_RESOLVED, alert, actor, "sos-resolved")
    return alert


# ----------------------------------------------------------------- action taken
@transaction.atomic
def add_action(alert, *, actor, action_type, description=""):
    alert = _lock(alert)
    description = (description or "").strip()
    if actor.role == Role.DRIVER:
        if alert.raised_by_id != actor.pk:
            raise PermissionDenied("You can only update your own SOS.")
        if action_type != Action.DRIVER_NOTE:
            raise ValidationError({"action_type": "Drivers can only post a DRIVER_NOTE."})
    else:
        _require_handler(alert, actor)
        if action_type not in STAFF_ACTION_TYPES:
            raise ValidationError({"action_type": "Not a valid action type for staff."})
    if alert.status == Status.RESOLVED:
        raise InvalidTransition("This SOS is resolved; no more actions can be added.")
    if action_type in (Action.NOTE, Action.DRIVER_NOTE) and len(description) < 3:
        raise ValidationError({"description": "Write the note (3+ characters)."})

    action = _record(alert, action_type, actor, description)
    summary = f"{action.get_action_type_display()}" + (f" - {description[:120]}" if description else "")
    if actor.role == Role.DRIVER:
        recipients = alert_recipients(alert)
    else:
        recipients = [alert.raised_by]
    notify(
        EventType.SOS_UPDATE, recipients, related=alert, actor=actor,
        context={"driver_name": _driver_name(alert), "actor_name": _name(actor), "summary": summary},
        dedupe_key=f"sos-update:{action.pk}",
    )
    return action


# ----------------------------------------------------------------- reminders (scheduled job)
def send_reminders(minutes=10, now=None):
    """Remind everyone about OPEN alerts nobody has acknowledged. Returns the number of reminders sent."""
    now = now or timezone.now()
    sent = 0
    open_alerts = SOSAlert.objects.filter(
        status=Status.OPEN, reminder_count__lt=settings.SOS_MAX_REMINDERS
    ).select_related("raised_by", "trip__supervisor")
    for alert in open_alerts:
        last = alert.last_reminder_at or alert.created_at
        if now - last < timedelta(minutes=minutes):
            continue
        waiting = int((now - alert.created_at).total_seconds() // 60)
        with transaction.atomic():
            alert.reminder_count += 1
            alert.last_reminder_at = now
            alert.save(update_fields=["reminder_count", "last_reminder_at", "updated_at"])
            _record(alert, Action.REMINDER_SENT, None, f"Reminder {alert.reminder_count}: waiting {waiting} minutes")
            notify(
                EventType.SOS_REMINDER, alert_recipients(alert), related=alert,
                context={"driver_name": _driver_name(alert), "category": alert.get_category_display(),
                         "minutes": waiting},
                dedupe_key=f"sos-reminder:{alert.pk}:{alert.reminder_count}",
            )
        sent += 1
    return sent

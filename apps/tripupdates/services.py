from django.db import transaction

from apps.notifications.constants import EventType
from apps.notifications.service import notify
from apps.trips.constants import TripStatus
from apps.trips.exceptions import InvalidTransition
from apps.trips.models import Trip

from .models import TripUpdate, TripUpdateAttachment


def _name(user):
    return user.get_full_name() or user.username


@transaction.atomic
def add_update(trip, *, actor, photos=(), **fields):
    """Create a driver update (with optional photos) on an IN_PROGRESS trip."""
    trip = Trip.objects.select_for_update().select_related("driver__user", "vehicle", "supervisor", "created_by").get(pk=trip.pk)
    if trip.driver_id is None or trip.driver.user_id != actor.pk:
        from rest_framework.exceptions import PermissionDenied

        raise PermissionDenied("Only the Driver assigned to this trip can post updates.")
    if trip.status != TripStatus.IN_PROGRESS:
        raise InvalidTransition(
            f"Updates can only be posted while the trip is in progress (current status: '{trip.get_status_display()}')."
        )
    update = TripUpdate.objects.create(trip=trip, created_by=actor, **fields)
    for photo in photos:
        TripUpdateAttachment.objects.create(update=update, file=photo, original_filename=photo.name[:255])
    km = fields.get("odometer_km")
    if km is not None and km > trip.vehicle.current_odometer_km:
        trip.vehicle.current_odometer_km = km
        trip.vehicle.save(update_fields=["current_odometer_km", "updated_at"])

    detail = fields.get("location_text") or fields.get("notes") or ""
    if fields.get("progress_percent") is not None and not detail:
        detail = f"{fields['progress_percent']}% complete"
    summary = f"{update.get_update_type_display()}" + (f" - {detail[:120]}" if detail else "")
    notify(
        EventType.TRIP_UPDATED, [trip.supervisor, trip.created_by], related=trip, actor=actor,
        context={"trip_no": trip.trip_no, "driver_name": _name(actor), "summary": summary},
        dedupe_key=f"trip-update:{update.pk}",
    )
    return update

from apps.core.constants import Role

from .constants import COMPLETION_STATES, TripStatus
from .models import Trip

DRIVER_VISIBLE = (TripStatus.ADMIN_APPROVED, TripStatus.IN_PROGRESS, TripStatus.CANCELLED, *COMPLETION_STATES)


def trips_visible_to(user, queryset=None):
    """Admin/Manager: all trips. Supervisor: trips assigned to them. Driver: their trips, only once Admin-approved."""
    qs = queryset if queryset is not None else Trip.objects.all()
    if user.role == Role.SUPERVISOR:
        return qs.filter(supervisor=user)
    if user.role == Role.DRIVER:
        # A Driver sees a trip only after the Admin's final approval; before that it is not theirs to run.
        return qs.filter(driver__user=user, admin_decided_at__isnull=False, status__in=DRIVER_VISIBLE)
    return qs

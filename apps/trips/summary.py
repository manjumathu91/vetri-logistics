"""Role-scoped trip counts for the mobile dashboards (GET /trips/summary/).

Counts only use the caller's visible trips (see access.trips_visible_to). Nothing here changes data.
"""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.core.constants import Role

from .access import trips_visible_to
from .constants import COMPLETION_STATES, SUPERVISOR_STAGE, TripStatus
from .models import Trip, TripVerification

S = TripStatus
REJECTED = (S.MANAGER_REJECTED, S.MANAGER_CORRECTION, S.ADMIN_REJECTED)


def _count(qs, **lookup):
    return qs.filter(**lookup).count()


def trip_summary(user):
    trips = trips_visible_to(user, Trip.objects.all())
    base = {
        "total": trips.count(),
        "submitted_to_manager": _count(trips, status=S.SUBMITTED_TO_MANAGER),
        "active": _count(trips, status=S.IN_PROGRESS),
        "completed": _count(trips, status__in=COMPLETION_STATES),
        "rejected": _count(trips, status__in=REJECTED),
    }
    if user.role == Role.DRIVER:
        return {**base, **_driver(user, trips)}
    return {**base, **_staff(user, trips)}


def _staff(user, trips):
    from apps.mechanical.access import expenses_visible_to, issues_visible_to
    from apps.mechanical.models import MechanicalExpense
    from apps.sos.access import sos_visible_to
    from apps.sos.models import SOSAlert
    from apps.tripupdates.models import TripUpdate

    stage = trips.filter(status__in=SUPERVISOR_STAGE)
    passed = TripVerification.objects.filter(
        is_current=True, trip_details_ok=True, driver_ok=True, vehicle_ok=True, documents_ok=True, inspection_ok=True
    ).values("trip_id")
    week_ago = timezone.now() - timedelta(days=7)
    return {
        "assigned": _count(trips, status=S.ASSIGNED_TO_SUPERVISOR),
        # supervisor-stage trips without a passed, current verification
        "pending_verification": stage.exclude(pk__in=passed).count(),
        "driver_assignment_pending": stage.filter(driver__isnull=True).count(),
        "manager_approved": _count(trips, status__in=(S.MANAGER_APPROVED, S.ADMIN_APPROVED)),
        "driver_updates": TripUpdate.objects.filter(trip__in=trips, created_at__gte=week_ago).count(),
        "mechanical_reports": issues_visible_to(user).count(),
        "pending_expense_verification": expenses_visible_to(user).filter(
            status=MechanicalExpense.Status.PENDING, stage=MechanicalExpense.Stage.DRIVER_SUBMITTED
        ).count(),
        "sos_alerts": sos_visible_to(user).filter(
            status__in=(SOSAlert.Status.OPEN, SOSAlert.Status.ACKNOWLEDGED)
        ).count(),
    }


def _driver(user, trips):
    from apps.mechanical.access import issues_visible_to

    # A Driver only ever sees trips after Admin final approval, so "upcoming" = approved, not yet started.
    upcoming = trips.filter(status=S.ADMIN_APPROVED)
    return {
        "approved": _count(trips, status=S.ADMIN_APPROVED),
        "upcoming": upcoming.count(),
        # active trips with no progress update in the last 24 hours
        "pending_updates": trips.filter(status=S.IN_PROGRESS).exclude(
            Q(updates__created_at__gte=timezone.now() - timedelta(hours=24))
        ).distinct().count(),
        "mechanical_reports": issues_visible_to(user).count(),
    }

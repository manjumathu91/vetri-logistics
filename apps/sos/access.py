from django.db.models import Q

from apps.core.constants import Role

from .models import SOSAlert


def sos_visible_to(user):
    """Admin/Manager: all alerts. Supervisor: alerts on their trips, plus alerts with no trip (so that an
    emergency without an active trip still reaches a supervisor). Driver: their own alerts."""
    qs = SOSAlert.objects.all()
    if user.role == Role.SUPERVISOR:
        return qs.filter(Q(trip__supervisor=user) | Q(trip__isnull=True))
    if user.role == Role.DRIVER:
        return qs.filter(raised_by=user)
    return qs

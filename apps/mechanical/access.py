from apps.trips.access import trips_visible_to

from .models import MechanicalExpense, MechanicalIssue


def issues_visible_to(user):
    return MechanicalIssue.objects.filter(trip__in=trips_visible_to(user))


def expenses_visible_to(user):
    return MechanicalExpense.objects.filter(trip__in=trips_visible_to(user))

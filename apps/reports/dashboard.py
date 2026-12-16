"""Role-shaped dashboard.

Admin      - everything: trips, queues, pending approvals, expenses (read-only), mechanical issues, SOS, fleet,
             people totals, compliance, system health.
Manager    - operational view: the same as Admin except `system`; `totals` only counts Drivers, Supervisors and
             vehicles (never Admin/Manager accounts).
Supervisor - only the trips assigned to them: trips, their queue, pending approvals, expenses, mechanical issues, SOS.
Drivers have no dashboard (403).
"""
from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.accounts.models import User
from apps.core.constants import Role
from apps.documents.models import Document
from apps.drivers.models import DriverProfile
from apps.mechanical.access import expenses_visible_to, issues_visible_to
from apps.mechanical.models import MechanicalExpense, MechanicalIssue
from apps.notifications.constants import DeliveryStatus
from apps.notifications.models import NotificationDelivery
from apps.sos.access import sos_visible_to
from apps.sos.models import SOSAlert
from apps.trips.access import trips_visible_to
from apps.trips.constants import COMPLETION_STATES, NEXT_ACTION_ROLE, TripStatus
from apps.vehicles.models import EXPIRY_FIELDS, Vehicle

from .common import money

EXPIRY_WINDOW_DAYS = 30
QUEUE_SIZE = 10
LATEST_SOS = 5


def _person(user):
    return (user.get_full_name() or user.username) if user else None


def _trip_section(user, today):
    trips = trips_visible_to(user)
    by_status = {s: 0 for s in TripStatus.values}
    for row in trips.order_by().values("status").annotate(n=Count("id")):
        by_status[row["status"]] = row["n"]
    mine = [s for s, r in NEXT_ACTION_ROLE.items() if r == user.role]
    finished = (*COMPLETION_STATES, TripStatus.CANCELLED)
    month_start = today.replace(day=1)
    section = {
        "total": sum(by_status.values()),
        "by_status": by_status,
        "in_progress": by_status[TripStatus.IN_PROGRESS],
        "awaiting_my_action": trips.filter(status__in=mine).count(),
        "scheduled_today": trips.filter(scheduled_start__date=today).exclude(status__in=finished).count(),
        "upcoming_next_7_days": trips.filter(
            scheduled_start__date__gt=today, scheduled_start__date__lte=today + timedelta(days=7)
        ).exclude(status__in=finished).count(),
        "completed_this_month": trips.filter(status__in=COMPLETION_STATES, completed_at__date__gte=month_start).count(),
    }
    queue = (
        trips.filter(status__in=mine).select_related("supervisor", "driver__user", "vehicle")
        .order_by("scheduled_start")[:QUEUE_SIZE]
    )
    return section, [
        {
            "id": t.pk, "trip_no": t.trip_no, "status": t.status, "origin": t.origin,
            "destination": t.destination, "scheduled_start": t.scheduled_start,
            "supervisor_name": _person(t.supervisor), "driver_name": _person(t.driver.user) if t.driver_id else None,
            "vehicle_registration": t.vehicle.registration_number,
        }
        for t in queue
    ]


def _expense_section(user):
    qs = expenses_visible_to(user)
    Status, Stage = MechanicalExpense.Status, MechanicalExpense.Stage
    by_status = {s: {"count": 0, "total": "0.00"} for s in Status.values}
    for row in qs.order_by().values("status").annotate(n=Count("id"), total=Sum("amount")):
        by_status[row["status"]] = {"count": row["n"], "total": money(row["total"])}
    if user.role == Role.MANAGER:
        mine = Q(status=Status.PENDING, stage=Stage.SUBMITTED_TO_MANAGER)
    elif user.role == Role.SUPERVISOR:
        mine = Q(status=Status.PENDING, stage__in=[Stage.DRIVER_SUBMITTED, Stage.SUPERVISOR_VERIFIED])
    else:  # Admin is read-only for expenses: nothing is ever waiting for the Admin
        mine = Q(pk__in=[])
    return {"by_status": by_status, "awaiting_my_action": qs.filter(mine).count()}


def _issue_section(user):
    """Mechanical issues the caller may see (Admin/Manager: all; Supervisor: on their trips).
    Open = REPORTED, in progress = UNDER_REPAIR, resolved = RESOLVED: these are the model's only three statuses."""
    Status = MechanicalIssue.Status
    qs = issues_visible_to(user)
    by_status = {s: 0 for s in Status.values}
    for row in qs.order_by().values("status").annotate(n=Count("id")):
        by_status[row["status"]] = row["n"]
    by_category = {c: 0 for c in MechanicalIssue.Category.values}
    for row in qs.order_by().values("category").annotate(n=Count("id")):
        by_category[row["category"]] = row["n"]
    return {
        "total": sum(by_status.values()),
        "open": by_status[Status.REPORTED],
        "in_progress": by_status[Status.UNDER_REPAIR],
        "resolved": by_status[Status.RESOLVED],
        "by_status": by_status,
        "by_category": by_category,
    }


def _approvals_section(user, trips, expenses):
    """One clear 'pending approvals' figure from the SAME visible querysets the other sections use.

    total = trips waiting for the Manager + trips waiting for the Admin's final approval + expenses waiting for the
    Manager's decision. `awaiting_my_approval` is the part this role itself decides (a Supervisor decides none)."""
    Status, Stage = MechanicalExpense.Status, MechanicalExpense.Stage
    trips_manager = trips.filter(status=TripStatus.SUBMITTED_TO_MANAGER).count()
    trips_admin = trips.filter(status=TripStatus.MANAGER_APPROVED).count()
    expenses_manager = expenses.filter(status=Status.PENDING, stage=Stage.SUBMITTED_TO_MANAGER).count()
    mine = {
        Role.MANAGER: trips_manager + expenses_manager,
        Role.ADMIN: trips_admin,
    }.get(user.role, 0)
    return {
        "total": trips_manager + trips_admin + expenses_manager,
        "trips_awaiting_manager": trips_manager,
        "trips_awaiting_admin": trips_admin,
        "expenses_awaiting_manager": expenses_manager,
        "awaiting_my_approval": mine,
    }


def _totals_section():
    """Headcounts for Admin and Manager. Only Driver, Supervisor and vehicle numbers: no Admin/Manager accounts."""
    drivers = DriverProfile.objects.all()
    supervisors = User.objects.filter(role=Role.SUPERVISOR)
    vehicles = Vehicle.objects.all()
    return {
        "drivers": {"total": drivers.count(), "active": drivers.filter(status=DriverProfile.Status.ACTIVE).count()},
        "supervisors": {"total": supervisors.count(), "active": supervisors.filter(is_active=True).count()},
        "vehicles": {"total": vehicles.count(), "active": vehicles.filter(status=Vehicle.Status.ACTIVE).count()},
    }


def _sos_section(user):
    qs = sos_visible_to(user)
    active = qs.filter(status__in=[SOSAlert.Status.OPEN, SOSAlert.Status.ACKNOWLEDGED])
    latest = active.select_related("raised_by", "trip").order_by("-created_at")[:LATEST_SOS]
    return {
        "active": active.count(),
        "unacknowledged": qs.filter(status=SOSAlert.Status.OPEN).count(),
        "latest_active": [
            {
                "id": a.pk, "category": a.category, "category_display": a.get_category_display(),
                "status": a.status, "location_text": a.location_text, "driver_name": _person(a.raised_by),
                "trip_no": a.trip.trip_no if a.trip_id else None, "raised_at": a.created_at,
            }
            for a in latest
        ],
    }


def _fleet_section():
    vehicles = {s: 0 for s in Vehicle.Status.values}
    for row in Vehicle.objects.order_by().values("status").annotate(n=Count("id")):
        vehicles[row["status"]] = row["n"]
    drivers = {s: 0 for s in DriverProfile.Status.values}
    for row in DriverProfile.objects.order_by().values("status").annotate(n=Count("id")):
        drivers[row["status"]] = row["n"]
    return {"vehicles": vehicles, "drivers": drivers}


def _compliance_section(today):
    limit = today + timedelta(days=EXPIRY_WINDOW_DAYS)
    live_drivers = DriverProfile.objects.exclude(status=DriverProfile.Status.INACTIVE)
    live_vehicles = Vehicle.objects.exclude(status=Vehicle.Status.INACTIVE)
    vehicle_expired = vehicle_expiring = 0
    for field in EXPIRY_FIELDS:
        vehicle_expired += live_vehicles.filter(**{f"{field}__lt": today}).count()
        vehicle_expiring += live_vehicles.filter(**{f"{field}__gte": today, f"{field}__lte": limit}).count()
    documents = Document.objects.filter(expiry_date__isnull=False).exclude(
        driver__status=DriverProfile.Status.INACTIVE
    ).exclude(vehicle__status=Vehicle.Status.INACTIVE)
    return {
        "window_days": EXPIRY_WINDOW_DAYS,
        "licences_expired": live_drivers.filter(license_expiry__lt=today).count(),
        "licences_expiring": live_drivers.filter(license_expiry__gte=today, license_expiry__lte=limit).count(),
        "vehicle_items_expired": vehicle_expired,
        "vehicle_items_expiring": vehicle_expiring,
        "documents_expired": documents.filter(expiry_date__lt=today).count(),
        "documents_expiring": documents.filter(expiry_date__gte=today, expiry_date__lte=limit).count(),
        "documents_unverified": Document.objects.filter(is_verified=False).count(),
    }


def _system_section():
    users = {role: 0 for role in Role.values}
    for row in User.objects.filter(is_active=True).order_by().values("role").annotate(n=Count("id")):
        users[row["role"]] = row["n"]
    return {
        "active_users_by_role": users,
        "failed_notification_deliveries": NotificationDelivery.objects.filter(status=DeliveryStatus.FAILED).count(),
        "pending_notification_deliveries": NotificationDelivery.objects.filter(status=DeliveryStatus.PENDING).count(),
    }


def build(user):
    today = timezone.localdate()
    trips, queue = _trip_section(user, today)
    data = {
        "role": user.role,
        "generated_at": timezone.now(),
        "trips": trips,
        "approval_queue": queue,
        "approvals": _approvals_section(user, trips_visible_to(user), expenses_visible_to(user)),
        "expenses": _expense_section(user),
        "mechanical_issues": _issue_section(user),
        "sos": _sos_section(user),
    }
    if user.role in (Role.ADMIN, Role.MANAGER):
        data["totals"] = _totals_section()
        data["fleet"] = _fleet_section()
        data["compliance"] = _compliance_section(today)
    if user.role == Role.ADMIN:
        data["system"] = _system_section()
    return data

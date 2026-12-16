"""Per-driver and per-vehicle performance tables (scoped to the trips the caller may see)."""
from collections import defaultdict

from django.db.models import Count, F, Q, Sum

from apps.mechanical.access import expenses_visible_to, issues_visible_to
from apps.mechanical.models import MechanicalExpense
from apps.sos.access import sos_visible_to
from apps.trips.access import trips_visible_to
from apps.trips.constants import COMPLETION_STATES, TripStatus

from .common import filters_echo, money, pct
from .trip_report import DISTANCE

DRIVER_ORDERING = ("trips", "completed", "distance_km", "on_time_rate_percent", "sos_count",
                   "expenses_approved_amount")
VEHICLE_ORDERING = ("trips", "completed", "distance_km", "issues", "approved_amount", "cost_per_km")
Status = MechanicalExpense.Status
COMPLETED = Q(status__in=COMPLETION_STATES)


def _trip_queryset(user, query):
    return trips_visible_to(user).filter(
        scheduled_start__date__gte=query["date_from"], scheduled_start__date__lte=query["date_to"]
    )


def _trip_metrics():
    return {
        "trips": Count("id"),
        "completed": Count("id", filter=COMPLETED),
        "cancelled": Count("id", filter=Q(status=TripStatus.CANCELLED)),
        "distance_km": Sum(DISTANCE, filter=COMPLETED),
        "timed": Count("id", filter=COMPLETED & Q(scheduled_end__isnull=False, actual_end__isnull=False)),
        "on_time": Count("id", filter=COMPLETED & Q(scheduled_end__isnull=False, actual_end__lte=F("scheduled_end"))),
    }


def _sorted(rows, ordering, limit):
    rows.sort(key=lambda r: (r[ordering] is None, -(r[ordering] or 0), str(r["label"])))
    return rows[:limit]


def _delays(trips, owner_field):
    """Average hours late (only trips that finished after their scheduled end) per owner id."""
    late = defaultdict(list)
    rows = trips.filter(COMPLETED, scheduled_end__isnull=False, actual_end__isnull=False).values_list(
        owner_field, "actual_end", "scheduled_end"
    )
    for owner, actual_end, scheduled_end in rows:
        late[owner].append(max(0.0, (actual_end - scheduled_end).total_seconds() / 3600))
    return {owner: round(sum(v) / len(v), 2) for owner, v in late.items()}


def drivers(user, query):
    trips = _trip_queryset(user, query).filter(driver__isnull=False)
    if query.get("driver"):
        trips = trips.filter(driver_id=query["driver"])
    base = {
        r["driver_id"]: r for r in trips.order_by().values(
            "driver_id", "driver__employee_code", "driver__user__first_name", "driver__user__last_name",
            "driver__user__username",
        ).annotate(**_trip_metrics())
    }
    delays = _delays(trips, "driver_id")

    sos = {
        r["driver_id"]: r["n"] for r in sos_visible_to(user).filter(
            created_at__date__gte=query["date_from"], created_at__date__lte=query["date_to"],
            driver_id__in=list(base),
        ).order_by().values("driver_id").annotate(n=Count("id"))
    }
    issues = {
        r["trip__driver_id"]: r["n"] for r in issues_visible_to(user).filter(
            created_at__date__gte=query["date_from"], created_at__date__lte=query["date_to"],
            trip__driver_id__in=list(base),
        ).order_by().values("trip__driver_id").annotate(n=Count("id"))
    }
    expenses = {
        r["trip__driver_id"]: r for r in expenses_visible_to(user).filter(
            expense_date__gte=query["date_from"], expense_date__lte=query["date_to"],
            trip__driver_id__in=list(base),
        ).order_by().values("trip__driver_id").annotate(
            approved=Sum("amount", filter=Q(status=Status.APPROVED)),
            rejected=Count("id", filter=Q(status=Status.REJECTED)),
        )
    }

    rows = []
    for driver_id, m in base.items():
        full = f"{m['driver__user__first_name']} {m['driver__user__last_name']}".strip()
        exp = expenses.get(driver_id, {})
        rows.append({
            "driver": driver_id, "employee_code": m["driver__employee_code"],
            "name": full or m["driver__user__username"], "label": m["driver__employee_code"],
            "trips": m["trips"], "completed": m["completed"], "cancelled": m["cancelled"],
            "distance_km": m["distance_km"] or 0,
            "on_time_rate_percent": pct(m["on_time"], m["timed"]),
            "avg_hours_late": delays.get(driver_id),
            "sos_count": sos.get(driver_id, 0), "mechanical_issues": issues.get(driver_id, 0),
            "expenses_approved_amount": float(exp.get("approved") or 0),
            "expenses_rejected_count": exp.get("rejected", 0),
        })
    rows = _sorted(rows, query["ordering"], query["limit"])
    for row in rows:
        row.pop("label")
        row["expenses_approved_amount"] = money(row["expenses_approved_amount"])
    return {"report": "driver-performance", "filters": filters_echo(query), "ordering": query["ordering"],
            "rows": rows}


def vehicles(user, query):
    trips = _trip_queryset(user, query)
    if query.get("vehicle"):
        trips = trips.filter(vehicle_id=query["vehicle"])
    base = {
        r["vehicle_id"]: r for r in trips.order_by().values(
            "vehicle_id", "vehicle__registration_number", "vehicle__status"
        ).annotate(**_trip_metrics())
    }
    issues = {
        r["trip__vehicle_id"]: r["n"] for r in issues_visible_to(user).filter(
            created_at__date__gte=query["date_from"], created_at__date__lte=query["date_to"],
            trip__vehicle_id__in=list(base),
        ).order_by().values("trip__vehicle_id").annotate(n=Count("id"))
    }
    expenses = {
        r["trip__vehicle_id"]: r for r in expenses_visible_to(user).filter(
            expense_date__gte=query["date_from"], expense_date__lte=query["date_to"],
            trip__vehicle_id__in=list(base),
        ).order_by().values("trip__vehicle_id").annotate(
            approved=Sum("amount", filter=Q(status=Status.APPROVED)),
            pending=Sum("amount", filter=Q(status=Status.PENDING)),
        )
    }
    rows = []
    for vehicle_id, m in base.items():
        exp = expenses.get(vehicle_id, {})
        approved = float(exp.get("approved") or 0)
        distance = m["distance_km"] or 0
        rows.append({
            "vehicle": vehicle_id, "registration_number": m["vehicle__registration_number"],
            "label": m["vehicle__registration_number"], "vehicle_status": m["vehicle__status"],
            "trips": m["trips"], "completed": m["completed"], "distance_km": distance,
            "issues": issues.get(vehicle_id, 0), "approved_amount": approved,
            "pending_amount": float(exp.get("pending") or 0),
            "cost_per_km": round(approved / distance, 2) if distance else None,
        })
    rows = _sorted(rows, query["ordering"], query["limit"])
    for row in rows:
        row.pop("label")
        row["approved_amount"] = money(row["approved_amount"])
        row["pending_amount"] = money(row["pending_amount"])
    return {"report": "vehicle-performance", "filters": filters_echo(query), "ordering": query["ordering"],
            "rows": rows}

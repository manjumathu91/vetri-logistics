from django.db.models import Count, ExpressionWrapper, F, IntegerField, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth

from apps.trips.access import trips_visible_to
from apps.trips.constants import COMPLETION_STATES, HistoryAction, TripStatus
from apps.trips.models import TripApprovalHistory

from .common import filters_echo, pct, to_date

GROUP_CHOICES = ("status", "day", "month", "driver", "vehicle", "supervisor")

DISTANCE = ExpressionWrapper(F("end_odometer_km") - F("start_odometer_km"), output_field=IntegerField())
COMPLETED = Q(status__in=COMPLETION_STATES)

METRICS = {
    "trips": Count("id"),
    "completed": Count("id", filter=COMPLETED),
    "cancelled": Count("id", filter=Q(status=TripStatus.CANCELLED)),
    "in_progress": Count("id", filter=Q(status=TripStatus.IN_PROGRESS)),
    "distance_km": Sum(DISTANCE, filter=COMPLETED),
    "timed": Count("id", filter=COMPLETED & Q(scheduled_end__isnull=False, actual_end__isnull=False)),
    "on_time": Count("id", filter=COMPLETED & Q(scheduled_end__isnull=False, actual_end__lte=F("scheduled_end"))),
}

GROUPS = {
    "status": ({}, ["status"]),
    "day": ({"period": TruncDate("scheduled_start")}, ["period"]),
    "month": ({"period": TruncMonth("scheduled_start")}, ["period"]),
    "driver": ({}, ["driver_id", "driver__employee_code"]),
    "vehicle": ({}, ["vehicle_id", "vehicle__registration_number"]),
    "supervisor": ({}, ["supervisor_id", "supervisor__username"]),
}


def _label(group_by, row):
    if group_by == "status":
        return row["status"], row["status"]
    if group_by in ("day", "month"):
        period = to_date(row["period"]).isoformat()
        return period, period
    key_field, label_field = GROUPS[group_by][1]
    return row[key_field], row[label_field] or "Unassigned"


def _finish(metrics):
    out = {
        "trips": metrics["trips"], "completed": metrics["completed"], "cancelled": metrics["cancelled"],
        "in_progress": metrics["in_progress"], "distance_km": metrics["distance_km"] or 0,
        "on_time": metrics["on_time"], "timed_trips": metrics["timed"],
        "on_time_rate_percent": pct(metrics["on_time"], metrics["timed"]),
    }
    return out


def build(user, query):
    qs = trips_visible_to(user).filter(
        scheduled_start__date__gte=query["date_from"], scheduled_start__date__lte=query["date_to"]
    )
    if query.get("driver"):
        qs = qs.filter(driver_id=query["driver"])
    if query.get("vehicle"):
        qs = qs.filter(vehicle_id=query["vehicle"])
    group_by = query["group_by"]
    annotations, fields = GROUPS[group_by]

    rows = []
    grouped = qs.annotate(**annotations).values(*fields).annotate(**METRICS).order_by(*fields)
    for raw in grouped:
        key, label = _label(group_by, raw)
        rows.append({"group": label, "key": key, **_finish(raw)})

    rejections = {"MANAGER": 0, "ADMIN": 0}
    for row in (
        TripApprovalHistory.objects.filter(trip__in=qs, action__in=(HistoryAction.REJECTED, HistoryAction.CORRECTION_REQUESTED))
        .order_by().values("stage").annotate(n=Count("id"))
    ):
        rejections[row["stage"]] = row["n"]

    return {
        "report": "trips-summary", "filters": filters_echo(query), "group_by": group_by,
        "totals": _finish(qs.aggregate(**METRICS)), "rows": rows, "rejections_by_stage": rejections,
    }

from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncMonth

from apps.mechanical.access import expenses_visible_to
from apps.mechanical.models import MechanicalExpense

from .common import filters_echo, money, to_date

GROUP_CHOICES = ("status", "month", "day", "vehicle", "driver", "mechanic", "category")
Status = MechanicalExpense.Status

METRICS = {
    "expenses": Count("id"),
    "total_amount": Sum("amount"),
    "approved_count": Count("id", filter=Q(status=Status.APPROVED)),
    "approved_amount": Sum("amount", filter=Q(status=Status.APPROVED)),
    "pending_count": Count("id", filter=Q(status=Status.PENDING)),
    "pending_amount": Sum("amount", filter=Q(status=Status.PENDING)),
    "rejected_count": Count("id", filter=Q(status=Status.REJECTED)),
    "rejected_amount": Sum("amount", filter=Q(status=Status.REJECTED)),
}

GROUPS = {
    "status": ({}, ["status"]),
    "month": ({"period": TruncMonth("expense_date")}, ["period"]),
    "day": ({}, ["expense_date"]),
    "vehicle": ({}, ["trip__vehicle_id", "trip__vehicle__registration_number"]),
    "driver": ({}, ["trip__driver_id", "trip__driver__employee_code"]),
    "mechanic": ({}, ["mechanic_id", "mechanic__name", "mechanic_name"]),
    "category": ({}, ["issue__category"]),
}


def _label(group_by, raw):
    if group_by == "status":
        return raw["status"], raw["status"]
    if group_by == "month":
        period = to_date(raw["period"]).isoformat()
        return period, period
    if group_by == "day":
        return raw["expense_date"].isoformat(), raw["expense_date"].isoformat()
    if group_by == "category":
        return raw["issue__category"], raw["issue__category"]
    if group_by == "mechanic":
        name = raw["mechanic__name"] or raw["mechanic_name"] or "Unspecified"
        return raw["mechanic_id"], name
    key_field, label_field = GROUPS[group_by][1]
    return raw[key_field], raw[label_field] or "Unassigned"


def _finish(m):
    return {
        "expenses": m["expenses"], "total_amount": money(m["total_amount"]),
        "approved_count": m["approved_count"], "approved_amount": money(m["approved_amount"]),
        "pending_count": m["pending_count"], "pending_amount": money(m["pending_amount"]),
        "rejected_count": m["rejected_count"], "rejected_amount": money(m["rejected_amount"]),
    }


def _average_decision_hours(qs):
    spans = qs.filter(decided_at__isnull=False, submitted_to_manager_at__isnull=False).values_list(
        "submitted_to_manager_at", "decided_at"
    )
    hours = [(decided - submitted).total_seconds() / 3600 for submitted, decided in spans]
    return round(sum(hours) / len(hours), 2) if hours else None


def build(user, query):
    qs = expenses_visible_to(user).filter(expense_date__gte=query["date_from"], expense_date__lte=query["date_to"])
    if query.get("driver"):
        qs = qs.filter(trip__driver_id=query["driver"])
    if query.get("vehicle"):
        qs = qs.filter(trip__vehicle_id=query["vehicle"])
    group_by = query["group_by"]
    annotations, fields = GROUPS[group_by]

    rows = []
    for raw in qs.annotate(**annotations).values(*fields).annotate(**METRICS).order_by(*fields):
        key, label = _label(group_by, raw)
        rows.append({"group": label, "key": key, **_finish(raw)})

    waiting = qs.filter(status=Status.PENDING, stage=MechanicalExpense.Stage.SUBMITTED_TO_MANAGER)
    waiting_totals = waiting.aggregate(n=Count("id"), total=Sum("amount"))
    return {
        "report": "expenses-summary", "filters": filters_echo(query), "group_by": group_by,
        "totals": _finish(qs.aggregate(**METRICS)), "rows": rows,
        "awaiting_manager": {"count": waiting_totals["n"], "amount": money(waiting_totals["total"])},
        "average_decision_hours": _average_decision_hours(qs),
    }

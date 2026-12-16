from collections import defaultdict

from django.utils import timezone

from apps.sos.access import sos_visible_to
from apps.sos.models import SOSAlert

from .common import filters_echo

GROUP_CHOICES = ("category", "status", "month", "day", "driver")


def _minutes(start, end):
    return (end - start).total_seconds() / 60


def _summarise(items):
    ack = [_minutes(i["created_at"], i["acknowledged_at"]) for i in items if i["acknowledged_at"]]
    res = [_minutes(i["created_at"], i["resolved_at"]) for i in items if i["resolved_at"]]
    count = lambda status: sum(1 for i in items if i["status"] == status)  # noqa: E731
    return {
        "alerts": len(items),
        "open": count(SOSAlert.Status.OPEN),
        "acknowledged": count(SOSAlert.Status.ACKNOWLEDGED),
        "resolved": count(SOSAlert.Status.RESOLVED),
        "avg_minutes_to_acknowledge": round(sum(ack) / len(ack), 1) if ack else None,
        "avg_minutes_to_resolve": round(sum(res) / len(res), 1) if res else None,
    }


def _key(group_by, item):
    local = timezone.localtime(item["created_at"])
    if group_by == "category":
        return item["category"], SOSAlert.Category(item["category"]).label
    if group_by == "status":
        return item["status"], item["status"]
    if group_by == "month":
        month = local.strftime("%Y-%m")
        return month, month
    if group_by == "day":
        day = local.date().isoformat()
        return day, day
    return item["driver_id"], item["driver__employee_code"] or "Unknown driver"


def build(user, query):
    qs = sos_visible_to(user).filter(
        created_at__date__gte=query["date_from"], created_at__date__lte=query["date_to"]
    )
    if query.get("driver"):
        qs = qs.filter(driver_id=query["driver"])
    if query.get("vehicle"):
        qs = qs.filter(trip__vehicle_id=query["vehicle"])
    items = list(qs.values(
        "category", "status", "driver_id", "driver__employee_code", "created_at", "acknowledged_at", "resolved_at"
    ))
    group_by = query["group_by"]
    grouped, labels = defaultdict(list), {}
    for item in items:
        key, label = _key(group_by, item)
        grouped[key].append(item)
        labels[key] = label
    rows = [
        {"group": labels[key], "key": key, **_summarise(group)}
        for key, group in sorted(grouped.items(), key=lambda kv: str(kv[0]))
    ]
    return {
        "report": "sos-summary", "filters": filters_echo(query), "group_by": group_by,
        "totals": _summarise(items), "rows": rows,
    }

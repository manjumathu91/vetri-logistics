"""Expiry alerts for driver licences, documents and vehicle compliance dates.

Run daily (cron / scheduler):  python manage.py send_expiry_alerts --days 30
Each item produces at most one alert per recipient per ISO week (deduplicated).
"""
from datetime import timedelta

from django.utils import timezone

from apps.core.constants import Role
from apps.documents.models import Document
from apps.drivers.models import DriverProfile
from apps.vehicles.models import Vehicle

from .constants import EventType
from .service import notify, users_with_roles

FIELD_LABELS = {
    "insurance_expiry": "insurance", "fitness_expiry": "fitness certificate",
    "permit_expiry": "permit", "pollution_expiry": "pollution certificate",
}


def _status_text(expiry, today):
    days = (expiry - today).days
    if days < 0:
        return f"expired on {expiry:%d-%m-%Y} ({-days} day(s) ago)"
    if days == 0:
        return f"expires today ({expiry:%d-%m-%Y})"
    return f"expires on {expiry:%d-%m-%Y} (in {days} day(s))"


def _driver_name(profile):
    return profile.user.get_full_name() or profile.user.username


def send_expiry_alerts(days=30, today=None):
    """Create expiry notifications. Returns {"documents": n, "licences": n, "vehicles": n}."""
    today = today or timezone.localdate()
    limit = today + timedelta(days=max(0, days))
    week = "{}-W{:02d}".format(*today.isocalendar()[:2])
    managers = users_with_roles(Role.ADMIN, Role.MANAGER)
    counts = {"documents": 0, "licences": 0, "vehicles": 0}

    documents = (
        Document.objects.filter(expiry_date__isnull=False, expiry_date__lte=limit)
        .exclude(driver__status=DriverProfile.Status.INACTIVE)
        .exclude(vehicle__status=Vehicle.Status.INACTIVE)
        .select_related("driver__user", "vehicle")
    )
    for doc in documents:
        recipients = list(managers)
        if doc.driver_id:
            recipients.append(doc.driver.user)
        created = notify(
            EventType.DOCUMENT_EXPIRING, recipients, related=doc,
            context={"document_type": doc.get_document_type_display(), "owner": doc.owner_label,
                     "status_text": _status_text(doc.expiry_date, today)},
            dedupe_key=f"doc-expiry:{doc.pk}:{doc.expiry_date}:{week}",
        )
        counts["documents"] += len(created)

    profiles = (
        DriverProfile.objects.filter(license_expiry__lte=limit)
        .exclude(status=DriverProfile.Status.INACTIVE).select_related("user")
    )
    for profile in profiles:
        created = notify(
            EventType.LICENSE_EXPIRING, [*managers, profile.user], related=profile,
            context={"owner": _driver_name(profile),
                     "status_text": _status_text(profile.license_expiry, today)},
            dedupe_key=f"licence-expiry:{profile.pk}:{profile.license_expiry}:{week}",
        )
        counts["licences"] += len(created)

    for vehicle in Vehicle.objects.exclude(status=Vehicle.Status.INACTIVE):
        for alert in vehicle.compliance_alerts(within_days=days):
            created = notify(
                EventType.VEHICLE_COMPLIANCE_EXPIRING, managers, related=vehicle,
                context={"owner": vehicle.registration_number, "item": FIELD_LABELS[alert["field"]],
                         "status_text": _status_text(alert["expiry_date"], today)},
                dedupe_key=f"vehicle-expiry:{vehicle.pk}:{alert['field']}:{alert['expiry_date']}:{week}",
            )
            counts["vehicles"] += len(created)
    return counts

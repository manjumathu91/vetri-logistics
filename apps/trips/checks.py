"""Automated verification checks a Supervisor sees before signing off a trip.

run_checks(trip) returns {"trip_details": [...], "driver": [...], "vehicle": [...], "documents": [...]}
where every list holds human-readable problems. Empty lists mean the area is clear.
"""
from datetime import timedelta

from django.conf import settings

from apps.documents.models import Document
from apps.drivers.models import DriverProfile
from apps.vehicles.models import EXPIRY_FIELDS, Vehicle

from .constants import BLOCKING
from .models import Trip

AREAS = ("trip_details", "driver", "vehicle", "documents", "inspection")
FIELD_LABELS = {
    "insurance_expiry": "insurance", "fitness_expiry": "fitness certificate",
    "permit_expiry": "permit", "pollution_expiry": "pollution certificate",
}


def _window(trip):
    end = trip.scheduled_end or trip.scheduled_start + timedelta(hours=settings.TRIP_DEFAULT_DURATION_HOURS)
    return trip.scheduled_start, end


def find_conflicts(trip, **lookup):
    """Other trips (occupying the same driver/vehicle) whose schedule overlaps this one."""
    start, end = _window(trip)
    conflicts = []
    for other in Trip.objects.exclude(pk=trip.pk).filter(status__in=BLOCKING, **lookup):
        other_start, other_end = _window(other)
        if other_start < end and other_end > start:
            conflicts.append(other)
    return conflicts


def _trip_details(trip):
    issues = []
    if not trip.origin.strip() or not trip.destination.strip():
        issues.append("Origin and destination are required.")
    if not trip.cargo_description.strip():
        issues.append("Cargo description is required.")
    if trip.scheduled_end and trip.scheduled_end <= trip.scheduled_start:
        issues.append("Scheduled end must be after the scheduled start.")
    capacity = trip.vehicle.capacity_tons
    if trip.cargo_weight_tons and capacity and trip.cargo_weight_tons > capacity:
        issues.append(f"Cargo weight {trip.cargo_weight_tons} t exceeds vehicle capacity {capacity} t.")
    return issues


def _driver(trip):
    driver = trip.driver
    if driver is None:
        return ["No driver is assigned."]
    issues = []
    if driver.status != DriverProfile.Status.ACTIVE:
        issues.append(f"Driver {driver.employee_code} is not active (status {driver.get_status_display()}).")
    if not driver.user.is_active:
        issues.append("Driver's login account is disabled.")
    if driver.license_expiry < trip.trip_date:
        issues.append(f"Driving licence expires on {driver.license_expiry:%d-%m-%Y}, before the trip date.")
    for other in find_conflicts(trip, driver=driver):
        issues.append(f"Driver is already scheduled on trip {other.trip_no} ({other.get_status_display()}).")
    return issues


def _vehicle(trip):
    vehicle = trip.vehicle
    issues = []
    if vehicle.status != Vehicle.Status.ACTIVE:
        issues.append(f"Vehicle {vehicle.registration_number} is not active (status {vehicle.get_status_display()}).")
    for field in EXPIRY_FIELDS:
        value = getattr(vehicle, field)
        if value is not None and value < trip.trip_date:
            issues.append(f"Vehicle {FIELD_LABELS[field]} expires on {value:%d-%m-%Y}, before the trip date.")
    for other in find_conflicts(trip, vehicle=vehicle):
        issues.append(f"Vehicle is already scheduled on trip {other.trip_no} ({other.get_status_display()}).")
    return issues


def _required_documents(trip, owner_field, owner, doc_types, label):
    issues = []
    for doc_type in doc_types:
        doc_type = doc_type.strip()
        if not doc_type:
            continue
        docs = list(Document.objects.filter(**{owner_field: owner}, document_type=doc_type))
        if not docs:
            issues.append(f"{label}: {doc_type} document is missing.")
            continue
        unexpired = [d for d in docs if d.expiry_date is None or d.expiry_date >= trip.trip_date]
        if not unexpired:
            issues.append(f"{label}: {doc_type} document has expired.")
        elif not any(d.is_verified for d in unexpired):
            issues.append(f"{label}: {doc_type} document is not verified.")
    return issues


def _documents(trip):
    issues = []
    if trip.driver is not None:
        issues += _required_documents(
            trip, "driver", trip.driver, settings.TRIP_REQUIRED_DRIVER_DOCS, "Driver"
        )
    issues += _required_documents(
        trip, "vehicle", trip.vehicle, settings.TRIP_REQUIRED_VEHICLE_DOCS, "Vehicle"
    )
    return issues


def _inspection(trip):
    """The vehicle needs a PASSED inspection that is recent enough (TRIP_INSPECTION_VALID_DAYS, default 7 days).
    The newest inspection decides: a later FAILED / NEEDS_REPAIR / PENDING inspection blocks the trip."""
    from django.utils import timezone
    from apps.inspections.models import VehicleInspection

    reg = trip.vehicle.registration_number
    latest = VehicleInspection.objects.filter(vehicle=trip.vehicle).order_by("-inspected_on", "-id").first()
    if latest is None:
        return [f"Vehicle {reg} has no inspection. Record a passed vehicle inspection first."]
    if latest.status != VehicleInspection.Status.PASSED:
        return [f"The latest inspection of vehicle {reg} ({latest.inspected_on:%d-%m-%Y}) is {latest.get_status_display()}. "
                "A passed inspection is required."]
    age = (timezone.localdate() - latest.inspected_on).days
    if age > settings.TRIP_INSPECTION_VALID_DAYS:
        return [f"The last passed inspection of vehicle {reg} is {age} days old "
                f"(valid for {settings.TRIP_INSPECTION_VALID_DAYS} days). Record a new inspection."]
    return []


def run_checks(trip):
    return {
        "trip_details": _trip_details(trip),
        "driver": _driver(trip),
        "vehicle": _vehicle(trip),
        "documents": _documents(trip),
        "inspection": _inspection(trip),
    }


def all_clear(results):
    return not any(results[area] for area in AREAS)

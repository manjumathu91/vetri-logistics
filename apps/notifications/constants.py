"""Channels, statuses and the event registry (titles, bodies, channels, required context)."""
from dataclasses import dataclass

from django.db import models


class Channel(models.TextChoices):
    PUSH = "PUSH", "Push"
    EMAIL = "EMAIL", "Email"
    SMS = "SMS", "SMS"


class DeliveryStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    SENT = "SENT", "Sent"
    FAILED = "FAILED", "Failed"
    SKIPPED = "SKIPPED", "Skipped"  # nothing to deliver to (no device / email / phone)


class Priority(models.TextChoices):
    NORMAL = "NORMAL", "Normal"
    HIGH = "HIGH", "High"


class EventType(models.TextChoices):
    # trip workflow
    TRIP_ASSIGNED_TO_SUPERVISOR = "TRIP_ASSIGNED_TO_SUPERVISOR", "Trip assigned to supervisor"
    TRIP_SUBMITTED_TO_MANAGER = "TRIP_SUBMITTED_TO_MANAGER", "Trip submitted to manager"
    TRIP_MANAGER_APPROVED = "TRIP_MANAGER_APPROVED", "Trip approved by manager"
    TRIP_MANAGER_REJECTED = "TRIP_MANAGER_REJECTED", "Trip rejected by manager"
    TRIP_MANAGER_CORRECTION = "TRIP_MANAGER_CORRECTION", "Correction requested by manager"
    TRIP_ADMIN_APPROVED = "TRIP_ADMIN_APPROVED", "Trip approved by admin"
    TRIP_ADMIN_REJECTED = "TRIP_ADMIN_REJECTED", "Trip rejected by admin"
    DRIVER_ASSIGNED = "DRIVER_ASSIGNED", "Driver assigned to trip"
    # driver updates
    TRIP_STARTED = "TRIP_STARTED", "Trip started"
    TRIP_UPDATED = "TRIP_UPDATED", "Driver trip update"
    TRIP_COMPLETED = "TRIP_COMPLETED", "Trip completed"
    TRIP_CANCELLED = "TRIP_CANCELLED", "Trip cancelled"
    # post-trip completion workflow
    COMPLETION_SUBMITTED = "COMPLETION_SUBMITTED", "Completion submitted to manager"
    COMPLETION_APPROVED = "COMPLETION_APPROVED", "Completion approved by manager"
    COMPLETION_RETURNED = "COMPLETION_RETURNED", "Completion returned for correction"
    TRIP_CLOSED = "TRIP_CLOSED", "Trip closed"
    # mechanical issues and expenses
    MECHANICAL_ISSUE_REPORTED = "MECHANICAL_ISSUE_REPORTED", "Mechanical issue reported"
    EXPENSE_SUBMITTED = "EXPENSE_SUBMITTED", "Expense submitted by driver"
    EXPENSE_SUBMITTED_TO_MANAGER = "EXPENSE_SUBMITTED_TO_MANAGER", "Expense submitted to manager"
    EXPENSE_APPROVED = "EXPENSE_APPROVED", "Expense approved"
    EXPENSE_REJECTED = "EXPENSE_REJECTED", "Expense rejected"
    EXPENSE_RETURNED = "EXPENSE_RETURNED", "Expense returned for correction"
    # SOS (internal company alert)
    SOS_CREATED = "SOS_CREATED", "SOS alert raised"
    SOS_ACKNOWLEDGED = "SOS_ACKNOWLEDGED", "SOS acknowledged"
    SOS_RESOLVED = "SOS_RESOLVED", "SOS resolved"
    SOS_UPDATE = "SOS_UPDATE", "SOS update"
    SOS_REMINDER = "SOS_REMINDER", "SOS not acknowledged"
    # master data
    DOCUMENT_VERIFIED = "DOCUMENT_VERIFIED", "Document verified"
    DOCUMENT_EXPIRING = "DOCUMENT_EXPIRING", "Document expiring"
    LICENSE_EXPIRING = "LICENSE_EXPIRING", "Driving licence expiring"
    VEHICLE_COMPLIANCE_EXPIRING = "VEHICLE_COMPLIANCE_EXPIRING", "Vehicle compliance expiring"
    # configuration check
    TEST = "TEST", "Test notification"


@dataclass(frozen=True)
class EventConfig:
    title: str
    body: str
    channels: tuple
    required: tuple = ()
    priority: str = Priority.NORMAL


P, E, S = Channel.PUSH, Channel.EMAIL, Channel.SMS

EVENTS = {
    EventType.TRIP_ASSIGNED_TO_SUPERVISOR: EventConfig(
        "New trip assigned", "Trip {trip_no} has been assigned to you for verification.",
        (P, E), ("trip_no",)),
    EventType.TRIP_SUBMITTED_TO_MANAGER: EventConfig(
        "Trip awaiting your approval", "Trip {trip_no} was verified and submitted by {actor_name}.",
        (P, E), ("trip_no", "actor_name")),
    EventType.TRIP_MANAGER_APPROVED: EventConfig(
        "Trip awaiting final approval", "Trip {trip_no} was approved by Manager {actor_name}.",
        (P, E), ("trip_no", "actor_name")),
    EventType.TRIP_MANAGER_REJECTED: EventConfig(
        "Trip rejected by Manager", "Trip {trip_no} was rejected by {actor_name}. Reason: {reason}",
        (P, E), ("trip_no", "actor_name", "reason")),
    EventType.TRIP_MANAGER_CORRECTION: EventConfig(
        "Correction requested by Manager", "Trip {trip_no}: {actor_name} asked for a correction. Reason: {reason}",
        (P, E), ("trip_no", "actor_name", "reason")),
    EventType.TRIP_ADMIN_APPROVED: EventConfig(
        "Trip approved", "Trip {trip_no} has final approval. The driver can now start the trip.",
        (P, E), ("trip_no",)),
    EventType.TRIP_ADMIN_REJECTED: EventConfig(
        "Trip rejected by Admin", "Trip {trip_no} was rejected by Admin {actor_name}. Reason: {reason}",
        (P, E), ("trip_no", "actor_name", "reason")),
    EventType.DRIVER_ASSIGNED: EventConfig(
        "Trip assigned to you", "You have been assigned to trip {trip_no}.",
        (P, S), ("trip_no",)),
    EventType.TRIP_STARTED: EventConfig(
        "Trip started", "{driver_name} started trip {trip_no}.", (P,), ("trip_no", "driver_name")),
    EventType.TRIP_UPDATED: EventConfig(
        "Driver update", "{driver_name} posted an update on trip {trip_no}: {summary}",
        (P,), ("trip_no", "driver_name", "summary")),
    EventType.TRIP_COMPLETED: EventConfig(
        "Trip completed", "{driver_name} completed trip {trip_no}.",
        (P, E), ("trip_no", "driver_name")),
    EventType.COMPLETION_SUBMITTED: EventConfig(
        "Trip completion awaiting review", "Supervisor verified the completion of trip {trip_no}. Please review it.",
        (P, E), ("trip_no",)),
    EventType.COMPLETION_APPROVED: EventConfig(
        "Trip completion awaiting closure", "Manager approved the completion of trip {trip_no}. Please close the trip.",
        (P, E), ("trip_no",)),
    EventType.COMPLETION_RETURNED: EventConfig(
        "Trip completion returned", "The completion of trip {trip_no} was returned by {actor_name}. Reason: {reason}",
        (P, E), ("trip_no", "actor_name", "reason")),
    EventType.TRIP_CLOSED: EventConfig(
        "Trip closed", "Trip {trip_no} has been closed by {actor_name}.",
        (P,), ("trip_no", "actor_name")),
    EventType.TRIP_CANCELLED: EventConfig(
        "Trip cancelled", "Trip {trip_no} was cancelled by {actor_name}. Reason: {reason}",
        (P, E), ("trip_no", "actor_name", "reason")),
    EventType.MECHANICAL_ISSUE_REPORTED: EventConfig(
        "Mechanical issue reported", "{driver_name} reported a mechanical issue on trip {trip_no}: {summary}",
        (P, E), ("trip_no", "driver_name", "summary")),
    EventType.EXPENSE_SUBMITTED: EventConfig(
        "Expense to verify", "{driver_name} submitted a mechanical expense of {amount} on trip {trip_no}.",
        (P,), ("trip_no", "driver_name", "amount")),
    EventType.EXPENSE_SUBMITTED_TO_MANAGER: EventConfig(
        "Expense awaiting approval", "Mechanical expense of {amount} on trip {trip_no} was verified by {actor_name}.",
        (P, E), ("trip_no", "actor_name", "amount")),
    EventType.EXPENSE_APPROVED: EventConfig(
        "Expense approved", "Mechanical expense of {amount} on trip {trip_no} was approved.",
        (P, E), ("trip_no", "amount")),
    EventType.EXPENSE_REJECTED: EventConfig(
        "Expense rejected", "Mechanical expense of {amount} on trip {trip_no} was rejected. Reason: {reason}",
        (P, E), ("trip_no", "amount", "reason")),
    EventType.EXPENSE_RETURNED: EventConfig(
        "Expense returned for correction",
        "Your supervisor returned the mechanical expense of {amount} on trip {trip_no}. Reason: {reason}",
        (P, E), ("trip_no", "amount", "reason")),
    EventType.SOS_CREATED: EventConfig(
        "SOS: {category}", "{driver_name} raised an SOS ({category}) on trip {trip_no}. {description}",
        (P, E, S), ("category", "driver_name", "trip_no"), Priority.HIGH),
    EventType.SOS_ACKNOWLEDGED: EventConfig(
        "SOS acknowledged", "SOS from {driver_name} was acknowledged by {actor_name}.",
        (P,), ("driver_name", "actor_name"), Priority.HIGH),
    EventType.SOS_RESOLVED: EventConfig(
        "SOS resolved", "SOS from {driver_name} was resolved by {actor_name}.",
        (P, E), ("driver_name", "actor_name")),
    EventType.SOS_UPDATE: EventConfig(
        "SOS update", "{actor_name} added an update to the SOS from {driver_name}: {summary}",
        (P,), ("actor_name", "driver_name", "summary"), Priority.HIGH),
    EventType.SOS_REMINDER: EventConfig(
        "SOS NOT ACKNOWLEDGED", "SOS from {driver_name} ({category}) has been waiting {minutes} minutes for acknowledgement.",
        (P, E, S), ("driver_name", "category", "minutes"), Priority.HIGH),
    EventType.DOCUMENT_VERIFIED: EventConfig(
        "Document verified", "{document_type} for {owner} was verified by {actor_name}.",
        (P,), ("document_type", "owner", "actor_name")),
    EventType.DOCUMENT_EXPIRING: EventConfig(
        "Document expiry alert", "{document_type} for {owner}: {status_text}.",
        (P, E), ("document_type", "owner", "status_text")),
    EventType.LICENSE_EXPIRING: EventConfig(
        "Driving licence expiry alert", "Licence of {owner}: {status_text}.",
        (P, E), ("owner", "status_text")),
    EventType.VEHICLE_COMPLIANCE_EXPIRING: EventConfig(
        "Vehicle compliance alert", "Vehicle {owner} {item}: {status_text}.",
        (P, E), ("owner", "item", "status_text")),
    EventType.TEST: EventConfig(
        "Test notification", "This is a test notification from Vetri Logistics.", (P, E, S)),
}


class _Context(dict):
    def __missing__(self, key):
        return "-"


def render(event, context):
    """Return (title, body) for an event. Raises ValueError for unknown events / missing context."""
    config = EVENTS.get(event)
    if config is None:
        raise ValueError(f"Unknown notification event: {event!r}")
    missing = [key for key in config.required if key not in context]
    if missing:
        raise ValueError(f"Event {event} needs context keys: {', '.join(missing)}")
    safe = _Context(
        {k: ("-" if v is None or v == "" else str(v)) for k, v in context.items()}
    )
    return config.title.format_map(safe), config.body.format_map(safe)

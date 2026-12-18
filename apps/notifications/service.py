"""Notification service: create in-app notifications and deliver them over push / email / SMS.

Usage from any module:
    from apps.notifications.service import notify
    notify(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [supervisor], context={"trip_no": "T-1"},
           related=trip, actor=request.user, dedupe_key=f"trip-assigned:{trip.pk}:{supervisor.pk}")

Deliveries run after the surrounding database transaction commits, so a rolled-back business
action never sends a message. A delivery failure never breaks the business action.
"""
import logging

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.constants import Role

from .channels import get_channel
from .constants import EVENTS, DeliveryStatus, render
from .models import DeviceToken, Notification, NotificationDelivery

logger = logging.getLogger(__name__)


def users_with_roles(*roles):
    """Active users holding any of the given roles."""
    return list(get_user_model().objects.filter(role__in=roles, is_active=True))


def trip_start_recipients(trip):
    """Trip-start alert: the trip's assigned Supervisor and every active Manager. NEVER Admins, never the Driver.
    Duplicates removed, order kept."""
    seen, out = set(), []
    for user in [trip.supervisor, *users_with_roles(Role.MANAGER)]:
        if user is not None and user.pk not in seen:
            seen.add(user.pk)
            out.append(user)
    return out


def trip_operations_recipients(trip):
    """Breakdown / mechanical-issue alert: the trip's Supervisor, the Manager who created it, and every active
    Manager and Admin. (Trip START uses trip_start_recipients, which excludes Admins.) Duplicates removed."""
    seen, out = set(), []
    for user in [trip.supervisor, trip.created_by, *users_with_roles(Role.MANAGER, Role.ADMIN)]:
        if user is not None and user.pk not in seen:
            seen.add(user.pk)
            out.append(user)
    return out


def notify(event, recipients, *, context=None, related=None, dedupe_key=None, actor=None,
           priority=None, data=None):
    """Create notifications (one per recipient) and schedule their delivery.

    - Inactive users and (when `actor` is given) the actor themself are skipped.
    - If `dedupe_key` is given, a recipient who already has a notification with that key is skipped,
      so repeated calls never create duplicates.
    Returns the list of newly created Notification objects.
    """
    config = EVENTS.get(event)
    title, body = render(event, context or {})  # raises ValueError for bad events / missing context

    if recipients is None:
        recipients = []
    elif not isinstance(recipients, (list, tuple, set)):
        try:
            recipients = list(recipients)
        except TypeError:
            recipients = [recipients]

    seen, unique = set(), []
    for user in recipients:
        if user is None or user.pk in seen:
            continue
        seen.add(user.pk)
        if not user.is_active or (actor is not None and user.pk == actor.pk):
            continue
        unique.append(user)

    related_type = related.__class__.__name__.lower() if related is not None else ""
    related_id = related.pk if related is not None else None
    created = []
    for user in unique:
        try:
            with transaction.atomic():
                notification = Notification.objects.create(
                    recipient=user, event=event, title=title[:200], body=body,
                    priority=priority or config.priority, data=data or {},
                    related_type=related_type, related_id=related_id,
                    dedupe_key=dedupe_key or "",
                )
                NotificationDelivery.objects.bulk_create([
                    NotificationDelivery(notification=notification, channel=channel)
                    for channel in config.channels
                ])
        except IntegrityError:
            logger.info("Duplicate notification skipped: %s for user %s", dedupe_key, user.pk)
            continue
        created.append(notification)

    if created:
        ids = [n.pk for n in created]
        transaction.on_commit(lambda: deliver_notifications(ids), robust=True)
    return created


def deliver_notifications(notification_ids):
    for notification in Notification.objects.filter(pk__in=notification_ids).select_related("recipient"):
        for delivery in notification.deliveries.filter(status=DeliveryStatus.PENDING):
            deliver_one(delivery)


def deliver_one(delivery):
    """Attempt one delivery. Never raises; the outcome is stored on the delivery row."""
    from .channels import SendResult

    delivery.attempts += 1
    delivery.last_attempt_at = timezone.now()
    try:
        result = get_channel(delivery.channel).send(delivery.notification)
    except Exception as exc:
        logger.exception("Notification delivery crashed (delivery %s)", delivery.pk)
        result = SendResult(DeliveryStatus.FAILED, delivery.provider, f"{type(exc).__name__}: {exc}"[:500])
    delivery.status = result.status
    delivery.provider = result.provider
    delivery.error = result.error[:500]
    if result.status == DeliveryStatus.SENT:
        delivery.sent_at = timezone.now()
    delivery.save()
    return delivery


def retry_delivery(delivery):
    """Retry a FAILED delivery now (admin action). Other statuses are returned unchanged."""
    if delivery.status != DeliveryStatus.FAILED:
        raise ValueError("Only FAILED deliveries can be retried.")
    delivery.notification.recipient  # prefetch for the channel
    return deliver_one(delivery)


def retry_failed(max_attempts=None):
    """Retry all FAILED deliveries that have attempts left. Returns (retried, now_sent)."""
    from django.conf import settings

    limit = max_attempts or settings.NOTIFICATION_MAX_ATTEMPTS
    retried = sent = 0
    qs = NotificationDelivery.objects.filter(
        status=DeliveryStatus.FAILED, attempts__lt=limit
    ).select_related("notification__recipient")
    for delivery in qs:
        retried += 1
        if deliver_one(delivery).status == DeliveryStatus.SENT:
            sent += 1
    return retried, sent


def register_device(user, token, platform):
    """Create or update a device token. A token moving to another user is reassigned."""
    return DeviceToken.objects.update_or_create(
        token=token, defaults={"user": user, "platform": platform, "is_active": True}
    )


def mark_read(notification):
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at", "updated_at"])
    return notification


def mark_all_read(user):
    return Notification.objects.filter(recipient=user, is_read=False).update(
        is_read=True, read_at=timezone.now(), updated_at=timezone.now()
    )

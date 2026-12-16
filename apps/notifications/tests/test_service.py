import string
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import make_user
from apps.notifications.constants import EVENTS, Channel, DeliveryStatus, EventType, Priority, render
from apps.notifications.models import Notification, NotificationDelivery
from apps.notifications.service import (
    deliver_notifications,
    notify,
    register_device,
    retry_failed,
    users_with_roles,
)

from .helpers import add_device, mock_mode

OPTIONAL_PLACEHOLDERS = {"description"}


class EventRegistryTests(TestCase):
    def test_every_event_is_configured(self):
        self.assertEqual(set(EVENTS), set(EventType.values))

    def test_channels_are_valid_and_templates_use_required_keys(self):
        formatter = string.Formatter()
        for event, config in EVENTS.items():
            with self.subTest(event=event):
                self.assertTrue(config.channels)
                for channel in config.channels:
                    self.assertIn(channel, Channel.values)
                names = {n for text in (config.title, config.body) for _, n, _, _ in formatter.parse(text) if n}
                self.assertLessEqual(names - OPTIONAL_PLACEHOLDERS, set(config.required))

    def test_every_event_renders_with_its_required_context(self):
        for event, config in EVENTS.items():
            with self.subTest(event=event):
                title, body = render(event, {key: "x" for key in config.required})
                self.assertTrue(title and body)
                self.assertNotIn("{", title + body)

    def test_missing_context_and_unknown_event(self):
        with self.assertRaises(ValueError):
            render(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, {})
        with self.assertRaises(ValueError):
            render("NOT_AN_EVENT", {})

    def test_optional_and_empty_values_render_as_dash(self):
        _, body = render(EventType.SOS_CREATED, {"category": "Road accident", "driver_name": "Ravi", "trip_no": ""})
        self.assertIn("trip -", body)
        self.assertIn("- ", body + " ")  # description missing -> "-"

    def test_sos_is_high_priority_on_all_channels_and_is_internal_only(self):
        config = EVENTS[EventType.SOS_CREATED]
        self.assertEqual(config.priority, Priority.HIGH)
        self.assertEqual(set(config.channels), {Channel.PUSH, Channel.EMAIL, Channel.SMS})
        _, body = render(EventType.SOS_CREATED, {"category": "Police case", "driver_name": "R", "trip_no": "T1"})
        self.assertNotIn("police has been", body.lower())


@mock_mode
class NotifyServiceTests(APITestCase):
    def setUp(self):
        self.user = make_user(Role.SUPERVISOR, "sup")

    def run_notify(self, *args, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            return notify(*args, **kwargs)

    def statuses(self, notification):
        return {d.channel: d.status for d in notification.deliveries.all()}

    def test_creates_notification_and_one_delivery_per_channel(self):
        (n,) = self.run_notify(
            EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [self.user], context={"trip_no": "T-100"},
        )
        self.assertEqual(n.recipient, self.user)
        self.assertEqual(n.title, "New trip assigned")
        self.assertIn("T-100", n.body)
        self.assertFalse(n.is_read)
        self.assertEqual(set(n.deliveries.values_list("channel", flat=True)), {"PUSH", "EMAIL"})

    def test_mock_delivery_outcomes(self):
        self.user.phone = "+919000000099"
        self.user.save()
        add_device(self.user)
        (n,) = self.run_notify(EventType.TEST, [self.user])
        self.assertEqual(self.statuses(n), {"PUSH": "SENT", "EMAIL": "SENT", "SMS": "SENT"})
        for delivery in n.deliveries.all():
            self.assertEqual(delivery.provider, "mock")
            self.assertEqual(delivery.attempts, 1)
            self.assertIsNotNone(delivery.sent_at)

    def test_missing_destinations_are_skipped(self):
        (n,) = self.run_notify(EventType.TEST, [self.user])  # no device, no phone
        self.assertEqual(self.statuses(n), {"PUSH": "SKIPPED", "EMAIL": "SENT", "SMS": "SKIPPED"})
        self.assertIn("device", n.deliveries.get(channel="PUSH").error.lower())

    def test_delivery_waits_for_transaction_commit(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            (n,) = notify(EventType.TEST, [self.user])
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(set(n.deliveries.values_list("status", flat=True)), {"PENDING"})
        callbacks[0]()
        self.assertNotIn("PENDING", set(n.deliveries.values_list("status", flat=True)))

    def test_dedupe_key_prevents_duplicates(self):
        kwargs = {"context": {"trip_no": "T1"}, "dedupe_key": "assign:T1"}
        self.assertEqual(len(self.run_notify(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [self.user], **kwargs)), 1)
        self.assertEqual(len(self.run_notify(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [self.user], **kwargs)), 0)
        self.assertEqual(Notification.objects.count(), 1)
        self.assertEqual(NotificationDelivery.objects.count(), 2)

    def test_same_dedupe_key_for_different_recipients_is_allowed(self):
        other = make_user(Role.SUPERVISOR, "sup2")
        created = self.run_notify(
            EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [self.user, other],
            context={"trip_no": "T1"}, dedupe_key="assign:T1",
        )
        self.assertEqual(len(created), 2)

    def test_empty_dedupe_key_never_blocks(self):
        for _ in range(2):
            self.run_notify(EventType.TEST, [self.user])
        self.assertEqual(Notification.objects.count(), 2)

    def test_actor_is_not_notified_about_their_own_action(self):
        manager = make_user(Role.MANAGER, "mgr")
        created = self.run_notify(
            EventType.TRIP_SUBMITTED_TO_MANAGER, [manager, self.user],
            context={"trip_no": "T1", "actor_name": "Sup"}, actor=self.user,
        )
        self.assertEqual([n.recipient for n in created], [manager])

    def test_inactive_and_duplicate_recipients_skipped(self):
        gone = make_user(Role.DRIVER, "gone")
        gone.is_active = False
        gone.save()
        created = self.run_notify(EventType.TEST, [self.user, self.user, gone, None])
        self.assertEqual([n.recipient for n in created], [self.user])

    def test_single_user_and_queryset_recipients(self):
        from apps.accounts.models import User

        self.assertEqual(len(self.run_notify(EventType.TEST, self.user)), 1)
        self.assertEqual(len(self.run_notify(EventType.TEST, User.objects.all())), 1)

    def test_related_object_and_priority_and_data(self):
        driver = make_user(Role.DRIVER, "drv")
        (n,) = self.run_notify(
            EventType.SOS_CREATED, [self.user], related=driver, data={"k": 1},
            context={"category": "Road accident", "driver_name": "R", "trip_no": "T1", "description": "Flat"},
        )
        self.assertEqual((n.related_type, n.related_id), ("user", driver.pk))
        self.assertEqual(n.priority, "HIGH")
        self.assertEqual(n.data, {"k": 1})
        self.assertIn("SOS: Road accident", n.title)

    def test_bad_event_or_context_raises_and_creates_nothing(self):
        with self.assertRaises(ValueError):
            notify("BOGUS", [self.user])
        with self.assertRaises(ValueError):
            notify(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [self.user], context={})
        self.assertEqual(Notification.objects.count(), 0)

    def test_channel_crash_is_recorded_not_raised(self):
        with patch("apps.notifications.channels.EmailChannel.send", side_effect=RuntimeError("smtp down")):
            (n,) = self.run_notify(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [self.user], context={"trip_no": "T"})
        email = n.deliveries.get(channel="EMAIL")
        self.assertEqual(email.status, DeliveryStatus.FAILED)
        self.assertIn("smtp down", email.error)
        self.assertEqual(n.deliveries.get(channel="PUSH").status, DeliveryStatus.SKIPPED)  # others still processed

    def test_deliver_is_idempotent_for_finished_deliveries(self):
        (n,) = self.run_notify(EventType.TEST, [self.user])
        deliver_notifications([n.pk])
        self.assertEqual(set(n.deliveries.values_list("attempts", flat=True)), {1})

    def test_users_with_roles_only_active(self):
        make_user(Role.MANAGER, "m1")
        m2 = make_user(Role.MANAGER, "m2")
        m2.is_active = False
        m2.save()
        make_user(Role.ADMIN, "a1")
        self.assertEqual({u.username for u in users_with_roles(Role.MANAGER, Role.ADMIN)}, {"m1", "a1"})

    def test_register_device_reassigns_token(self):
        a, b = make_user(Role.DRIVER, "da"), make_user(Role.DRIVER, "db")
        device, created = register_device(a, "shared-token-123456", "ANDROID")
        self.assertTrue(created)
        device, created = register_device(b, "shared-token-123456", "IOS")
        self.assertFalse(created)
        self.assertEqual((device.user, device.platform), (b, "IOS"))
        self.assertEqual(a.device_tokens.count(), 0)

    def test_retry_failed_respects_attempt_limit(self):
        with patch("apps.notifications.channels.EmailChannel.send", side_effect=RuntimeError("down")):
            (n,) = self.run_notify(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, [self.user], context={"trip_no": "T"})
        delivery = n.deliveries.get(channel="EMAIL")
        self.assertEqual(retry_failed(max_attempts=3), (1, 1))  # provider works again (mock) -> sent
        delivery.refresh_from_db()
        self.assertEqual((delivery.status, delivery.attempts), ("SENT", 2))
        NotificationDelivery.objects.filter(pk=delivery.pk).update(status="FAILED", attempts=3)
        self.assertEqual(retry_failed(max_attempts=3), (0, 0))

from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user
from apps.notifications.constants import EventType
from apps.notifications.models import DeviceToken, Notification, NotificationDelivery
from apps.notifications.service import notify

from .helpers import mock_mode


@mock_mode
class NotificationApiBase(AuthMixin, APITestCase):
    def setUp(self):
        self.admin = make_user(Role.ADMIN, "adm")
        self.manager = make_user(Role.MANAGER, "mgr")
        self.supervisor = make_user(Role.SUPERVISOR, "sup")
        self.driver = make_driver("N1").user
        self.users = [self.admin, self.manager, self.supervisor, self.driver]

    def make(self, user, event=EventType.TRIP_ASSIGNED_TO_SUPERVISOR, **kwargs):
        kwargs.setdefault("context", {"trip_no": "T1"})
        with self.captureOnCommitCallbacks(execute=True):
            (n,) = notify(event, [user], **kwargs)
        return n


class NotificationListTests(NotificationApiBase):
    def test_anonymous_denied(self):
        self.assertEqual(self.client.get(reverse("notification-list")).status_code, 401)

    def test_each_role_sees_only_their_own(self):
        for user in self.users:
            self.make(user)
            self.make(user, EventType.TEST, context={})
        for user in self.users:
            with self.subTest(role=user.role):
                self.auth(user)
                resp = self.client.get(reverse("notification-list"))
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.data["count"], 2)
                self.assertTrue(all(Notification.objects.get(pk=r["id"]).recipient == user for r in resp.data["results"]))

    def test_item_shape_includes_delivery_summary(self):
        n = self.make(self.manager)
        self.auth(self.manager)
        item = self.client.get(reverse("notification-detail", args=[n.pk])).data
        self.assertEqual(item["event"], "TRIP_ASSIGNED_TO_SUPERVISOR")
        self.assertEqual({d["channel"] for d in item["deliveries"]}, {"PUSH", "EMAIL"})
        self.assertNotIn("recipient", item)

    def test_cannot_read_others_notification(self):
        n = self.make(self.manager)
        self.auth(self.supervisor)
        self.assertEqual(self.client.get(reverse("notification-detail", args=[n.pk])).status_code, 404)
        self.auth(self.admin)  # even Admin only sees their own here
        self.assertEqual(self.client.get(reverse("notification-detail", args=[n.pk])).status_code, 404)

    def test_filters(self):
        a = self.make(self.manager)
        b = self.make(self.manager, EventType.TEST, context={})
        self.make(self.manager, EventType.SOS_CREATED,
                  context={"category": "Road accident", "driver_name": "R", "trip_no": "T"})
        self.auth(self.manager)
        self.client.post(reverse("notification-read", args=[a.pk]))
        url = reverse("notification-list")
        self.assertEqual(self.client.get(url, {"is_read": "true"}).data["count"], 1)
        self.assertEqual(self.client.get(url, {"is_read": "false"}).data["count"], 2)
        self.assertEqual(self.client.get(url, {"event": "TEST"}).data["results"][0]["id"], b.pk)
        self.assertEqual(self.client.get(url, {"priority": "HIGH"}).data["count"], 1)
        self.assertEqual(self.client.get(url, {"search": "SOS"}).data["count"], 1)
        self.assertEqual(self.client.get(url, {"date_from": "2999-01-01"}).data["count"], 0)

    def test_newest_first(self):
        first = self.make(self.manager)
        second = self.make(self.manager, EventType.TEST, context={})
        self.auth(self.manager)
        ids = [r["id"] for r in self.client.get(reverse("notification-list")).data["results"]]
        self.assertEqual(ids, [second.pk, first.pk])


class NotificationActionTests(NotificationApiBase):
    def test_mark_read_is_idempotent(self):
        n = self.make(self.manager)
        self.auth(self.manager)
        url = reverse("notification-read", args=[n.pk])
        first = self.client.post(url)
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.data["is_read"])
        stamp = first.data["read_at"]
        self.assertEqual(self.client.post(url).data["read_at"], stamp)

    def test_cannot_mark_others_read(self):
        n = self.make(self.manager)
        self.auth(self.supervisor)
        self.assertEqual(self.client.post(reverse("notification-read", args=[n.pk])).status_code, 404)
        n.refresh_from_db()
        self.assertFalse(n.is_read)

    def test_unread_count_and_read_all(self):
        for _ in range(3):
            self.make(self.manager, EventType.TEST, context={})
        self.make(self.supervisor, EventType.TEST, context={})
        self.auth(self.manager)
        self.assertEqual(self.client.get(reverse("notification-unread-count")).data, {"unread": 3})
        self.assertEqual(self.client.post(reverse("notification-read-all")).data, {"updated": 3})
        self.assertEqual(self.client.get(reverse("notification-unread-count")).data, {"unread": 0})
        self.assertEqual(self.client.post(reverse("notification-read-all")).data, {"updated": 0})
        self.assertEqual(Notification.objects.get(recipient=self.supervisor).is_read, False)

    def test_delete_own_only(self):
        mine = self.make(self.manager)
        theirs = self.make(self.supervisor)
        self.auth(self.manager)
        self.assertEqual(self.client.delete(reverse("notification-detail", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.delete(reverse("notification-detail", args=[mine.pk])).status_code, 204)
        self.assertTrue(Notification.objects.filter(pk=theirs.pk).exists())
        self.assertFalse(Notification.objects.filter(pk=mine.pk).exists())

    def test_notifications_are_not_creatable_or_editable_via_api(self):
        n = self.make(self.manager)
        self.auth(self.admin)
        self.assertEqual(self.client.post(reverse("notification-list"), {"title": "x"}, format="json").status_code, 405)
        self.auth(self.manager)
        self.assertEqual(
            self.client.patch(reverse("notification-detail", args=[n.pk]), {"title": "x"}, format="json").status_code, 405
        )

    def test_send_test_admin_only(self):
        for user in (self.manager, self.supervisor, self.driver):
            self.auth(user)
            self.assertEqual(self.client.post(reverse("notification-send-test")).status_code, 403)
        self.auth(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(reverse("notification-send-test"))
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["event"], "TEST")
        self.assertEqual({d["channel"] for d in resp.data["deliveries"]}, {"PUSH", "EMAIL", "SMS"})
        self.assertEqual(Notification.objects.filter(recipient=self.admin).count(), 1)


class DeviceApiTests(NotificationApiBase):
    URL_TOKEN = "fcm-token-abcdefghijklmnop"

    def register(self, **over):
        data = {"token": self.URL_TOKEN, "platform": "ANDROID"}
        data.update(over)
        return self.client.post(reverse("device-list"), data, format="json")

    def test_every_role_can_register(self):
        for i, user in enumerate(self.users):
            self.auth(user)
            resp = self.register(token=f"token-for-user-{i}-xxxxxx")
            self.assertEqual(resp.status_code, 201, resp.data)
            self.assertEqual(DeviceToken.objects.get(token=f"token-for-user-{i}-xxxxxx").user, user)

    def test_anonymous_denied(self):
        self.assertEqual(self.register().status_code, 401)

    def test_register_twice_is_upsert(self):
        self.auth(self.driver)
        self.assertEqual(self.register().status_code, 201)
        self.assertEqual(self.register(platform="IOS").status_code, 200)
        self.assertEqual(DeviceToken.objects.count(), 1)
        self.assertEqual(DeviceToken.objects.get().platform, "IOS")

    def test_token_moves_to_new_user_on_shared_phone(self):
        self.auth(self.driver)
        self.register()
        self.auth(self.supervisor)
        self.assertEqual(self.register().status_code, 200)
        self.assertEqual(DeviceToken.objects.get().user, self.supervisor)
        self.auth(self.driver)
        self.assertEqual(self.client.get(reverse("device-list")).data["count"], 0)

    def test_reactivates_inactive_token(self):
        DeviceToken.objects.create(user=self.driver, token=self.URL_TOKEN, platform="ANDROID", is_active=False)
        self.auth(self.driver)
        self.register()
        self.assertTrue(DeviceToken.objects.get().is_active)

    def test_validation(self):
        self.auth(self.driver)
        self.assertEqual(self.register(token="short").status_code, 400)
        self.assertEqual(self.register(platform="WINDOWS").status_code, 400)
        self.assertEqual(self.client.post(reverse("device-list"), {}, format="json").status_code, 400)

    def test_list_and_delete_own_only(self):
        mine = DeviceToken.objects.create(user=self.driver, token="mine-token-123456", platform="IOS")
        theirs = DeviceToken.objects.create(user=self.supervisor, token="their-token-123456", platform="IOS")
        self.auth(self.driver)
        self.assertEqual(self.client.get(reverse("device-list")).data["count"], 1)
        self.assertEqual(self.client.delete(reverse("device-detail", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.delete(reverse("device-detail", args=[mine.pk])).status_code, 204)

    def test_unregister_by_token(self):
        DeviceToken.objects.create(user=self.driver, token="mine-token-123456", platform="IOS")
        DeviceToken.objects.create(user=self.supervisor, token="their-token-123456", platform="IOS")
        self.auth(self.driver)
        self.assertEqual(self.client.post(reverse("device-unregister"), {"token": "their-token-123456"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(reverse("device-unregister"), {"token": "mine-token-123456"}, format="json").status_code, 204)
        self.assertEqual(DeviceToken.objects.count(), 1)


class DeliveryLogTests(NotificationApiBase):
    def setUp(self):
        super().setUp()
        self.supervisor.phone = "9000000002"
        self.supervisor.save()
        self.ok = self.make(self.manager)
        with override_settings(NOTIFICATION_MODE="live"):  # Twilio not configured -> SMS FAILED
            self.failed = self.make(self.supervisor, EventType.DRIVER_ASSIGNED, context={"trip_no": "T2"})

    def test_admin_only(self):
        for user in (self.manager, self.supervisor, self.driver):
            self.auth(user)
            self.assertEqual(self.client.get(reverse("delivery-list")).status_code, 403)
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("delivery-list")).status_code, 401)

    def test_admin_sees_all_deliveries_with_filters(self):
        self.auth(self.admin)
        url = reverse("delivery-list")
        self.assertEqual(self.client.get(url).data["count"], NotificationDelivery.objects.count())
        failed = self.client.get(url, {"status": "FAILED"})
        self.assertTrue(failed.data["count"] >= 1)
        self.assertTrue(all(r["status"] == "FAILED" for r in failed.data["results"]))
        self.assertIn("error", failed.data["results"][0])
        self.assertEqual(self.client.get(url, {"event": "DRIVER_ASSIGNED"}).data["count"], 2)
        self.assertEqual(self.client.get(url, {"recipient": self.manager.pk}).data["count"], 2)
        self.assertEqual(self.client.get(url, {"channel": "SMS"}).data["count"], 1)

    def test_retry_failed_delivery(self):
        failed = NotificationDelivery.objects.get(notification=self.failed, status="FAILED")
        self.auth(self.admin)
        resp = self.client.post(reverse("delivery-retry", args=[failed.pk]))  # back in mock mode: succeeds
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "SENT")
        self.assertEqual(resp.data["attempts"], 2)

    def test_retry_non_failed_is_rejected(self):
        sent = NotificationDelivery.objects.filter(status="SENT").first()
        self.auth(self.admin)
        self.assertEqual(self.client.post(reverse("delivery-retry", args=[sent.pk])).status_code, 400)

    def test_manager_cannot_retry(self):
        failed = NotificationDelivery.objects.filter(status="FAILED").first()
        self.auth(self.manager)
        self.assertEqual(self.client.post(reverse("delivery-retry", args=[failed.pk])).status_code, 403)

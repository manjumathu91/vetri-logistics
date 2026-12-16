import io
import sys
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.core import mail
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import make_user
from apps.notifications.channels import SmsChannel
from apps.notifications.constants import EventType
from apps.notifications.models import DeviceToken
from apps.notifications.service import notify, retry_delivery

from .helpers import add_device, fake_firebase, fake_urlopen, live_mode

TWILIO = dict(TWILIO_ACCOUNT_SID="AC123", TWILIO_AUTH_TOKEN="secret", TWILIO_FROM_NUMBER="+15550001111")


class ChannelBase(APITestCase):
    def setUp(self):
        self.user = make_user(Role.MANAGER, "mgr")
        self.user.phone = "9000000001"  # 10 digits, no country code
        self.user.save()

    def send(self, event=EventType.TEST, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            (n,) = notify(event, [self.user], **kwargs)
        return {d.channel: d for d in n.deliveries.all()}


@live_mode
class EmailLiveTests(ChannelBase):
    def test_email_is_sent_through_django_backend(self):
        deliveries = self.send()
        self.assertEqual(deliveries["EMAIL"].status, "SENT")
        self.assertEqual(deliveries["EMAIL"].provider, "email")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertTrue(mail.outbox[0].subject.startswith("[Vetri Logistics]"))

    def test_user_without_email_is_skipped(self):
        self.user.email = ""
        self.user.save()
        deliveries = self.send()
        self.assertEqual(deliveries["EMAIL"].status, "SKIPPED")
        self.assertEqual(len(mail.outbox), 0)

    def test_backend_error_marks_failed(self):
        with patch("apps.notifications.channels.send_mail", side_effect=OSError("connection refused")):
            deliveries = self.send()
        self.assertEqual(deliveries["EMAIL"].status, "FAILED")
        self.assertIn("connection refused", deliveries["EMAIL"].error)


@live_mode
class SmsLiveTests(ChannelBase):
    def test_not_configured_is_failed_not_crash(self):
        deliveries = self.send()
        self.assertEqual(deliveries["SMS"].status, "FAILED")
        self.assertIn("not configured", deliveries["SMS"].error)

    def test_twilio_success(self):
        opener = fake_urlopen()
        with override_settings(**TWILIO), patch("apps.notifications.channels.urlopen", opener):
            deliveries = self.send()
        self.assertEqual(deliveries["SMS"].status, "SENT")
        self.assertEqual(deliveries["SMS"].provider, "twilio")
        request = opener.call_args[0][0]
        self.assertIn("/Accounts/AC123/Messages.json", request.full_url)
        self.assertEqual(request.get_method(), "POST")
        self.assertIn("%2B919000000001", request.data.decode())  # +91 added to the 10-digit number
        self.assertTrue(request.get_header("Authorization").startswith("Basic "))

    def test_twilio_http_error(self):
        error = HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b"bad credentials"))
        with override_settings(**TWILIO), patch("apps.notifications.channels.urlopen", side_effect=error):
            deliveries = self.send()
        self.assertEqual(deliveries["SMS"].status, "FAILED")
        self.assertIn("HTTP 401", deliveries["SMS"].error)
        self.assertIn("bad credentials", deliveries["SMS"].error)

    def test_twilio_network_error(self):
        with override_settings(**TWILIO), patch(
            "apps.notifications.channels.urlopen", side_effect=URLError("no route")
        ):
            deliveries = self.send()
        self.assertEqual(deliveries["SMS"].status, "FAILED")
        self.assertIn("URLError", deliveries["SMS"].error)

    def test_unexpected_status_is_failed(self):
        with override_settings(**TWILIO), patch("apps.notifications.channels.urlopen", fake_urlopen(status=500)):
            deliveries = self.send()
        self.assertEqual(deliveries["SMS"].status, "FAILED")

    def test_no_phone_skipped(self):
        self.user.phone = ""
        self.user.save()
        self.assertEqual(self.send()["SMS"].status, "SKIPPED")

    def test_to_e164(self):
        self.assertEqual(SmsChannel.to_e164("9000000001"), "+919000000001")
        self.assertEqual(SmsChannel.to_e164("09000000001"), "+919000000001")
        self.assertEqual(SmsChannel.to_e164("+14155550100"), "+14155550100")
        self.assertEqual(SmsChannel.to_e164("919000000001"), "+919000000001")

    def test_long_text_truncated(self):
        opener = fake_urlopen()
        with override_settings(**TWILIO), patch("apps.notifications.channels.urlopen", opener):
            self.send(
                EventType.SOS_CREATED,
                context={"category": "Road accident", "driver_name": "R", "trip_no": "T",
                         "description": "x" * 1000},
            )
        from urllib.parse import parse_qs

        body = parse_qs(opener.call_args[0][0].data.decode())["Body"][0]
        self.assertLessEqual(len(body), 320)


@live_mode
class PushLiveTests(ChannelBase):
    def test_no_device_skipped(self):
        self.assertEqual(self.send()["PUSH"].status, "SKIPPED")

    def test_not_configured(self):
        add_device(self.user)
        deliveries = self.send()
        self.assertEqual(deliveries["PUSH"].status, "FAILED")
        self.assertIn("FCM_CREDENTIALS_FILE", deliveries["PUSH"].error)

    def test_firebase_package_missing(self):
        add_device(self.user)
        with override_settings(FCM_CREDENTIALS_FILE="/x.json"), patch.dict(sys.modules, {"firebase_admin": None}):
            deliveries = self.send()
        self.assertEqual(deliveries["PUSH"].status, "FAILED")
        self.assertIn("firebase-admin", deliveries["PUSH"].error)

    def test_fcm_success_sends_to_every_active_device(self):
        add_device(self.user, "token-one-1234567")
        add_device(self.user, "token-two-1234567")
        DeviceToken.objects.create(user=self.user, token="token-off-1234567", platform="WEB", is_active=False)
        modules, state = fake_firebase()
        with override_settings(FCM_CREDENTIALS_FILE="/x.json"), patch.dict(sys.modules, modules):
            deliveries = self.send(EventType.TRIP_ASSIGNED_TO_SUPERVISOR, context={"trip_no": "T9"})
        self.assertEqual(deliveries["PUSH"].status, "SENT")
        self.assertEqual(deliveries["PUSH"].provider, "fcm")
        self.assertEqual({m.token for m in state["sent"]}, {"token-one-1234567", "token-two-1234567"})
        message = state["sent"][0]
        self.assertEqual(message.notification.title, "New trip assigned")
        self.assertEqual(message.data["event"], "TRIP_ASSIGNED_TO_SUPERVISOR")
        self.assertTrue(all(isinstance(v, str) for v in message.data.values()))

    def test_invalid_token_deactivated_and_others_still_sent(self):
        add_device(self.user, "token-good-123456")
        add_device(self.user, "token-dead-123456")

        class UnregisteredError(Exception):
            pass

        def flaky(message):
            if message.token == "token-dead-123456":
                raise UnregisteredError("not registered")
            return "ok"

        modules, _ = fake_firebase(send=flaky)
        with override_settings(FCM_CREDENTIALS_FILE="/x.json"), patch.dict(sys.modules, modules):
            deliveries = self.send()
        self.assertEqual(deliveries["PUSH"].status, "SENT")
        self.assertIn("UnregisteredError", deliveries["PUSH"].error)
        self.assertFalse(DeviceToken.objects.get(token="token-dead-123456").is_active)
        self.assertTrue(DeviceToken.objects.get(token="token-good-123456").is_active)

    def test_all_devices_failing_is_failed(self):
        add_device(self.user)

        def boom(message):
            raise RuntimeError("fcm outage")

        modules, _ = fake_firebase(send=boom)
        with override_settings(FCM_CREDENTIALS_FILE="/x.json"), patch.dict(sys.modules, modules):
            deliveries = self.send()
        self.assertEqual(deliveries["PUSH"].status, "FAILED")
        self.assertIn("fcm outage", deliveries["PUSH"].error)
        self.assertEqual(DeviceToken.objects.filter(is_active=True).count(), 1)  # transient errors keep the token


@live_mode
class RetryAfterFixTests(ChannelBase):
    def test_failed_sms_can_be_retried_after_configuration(self):
        delivery = self.send()["SMS"]
        self.assertEqual(delivery.status, "FAILED")
        with override_settings(**TWILIO), patch("apps.notifications.channels.urlopen", fake_urlopen()):
            delivery = retry_delivery(delivery)
        self.assertEqual((delivery.status, delivery.attempts), ("SENT", 2))

    def test_only_failed_can_be_retried(self):
        delivery = self.send()["EMAIL"]
        with self.assertRaises(ValueError):
            retry_delivery(delivery)

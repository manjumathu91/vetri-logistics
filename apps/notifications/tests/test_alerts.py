import shutil
import tempfile
from datetime import timedelta
from io import StringIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user, make_vehicle
from apps.documents import services as document_services
from apps.notifications.alerts import send_expiry_alerts
from apps.notifications.models import Notification

from .helpers import mock_mode

TEMP_MEDIA = tempfile.mkdtemp(prefix="vetri_notif_media_")


def pdf():
    return SimpleUploadedFile("d.pdf", b"%PDF-1.4 x", content_type="application/pdf")


@mock_mode
@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class ExpiryAlertTests(AuthMixin, APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        today = timezone.localdate()
        self.today = today
        self.admin = make_user(Role.ADMIN, "adm")
        self.manager = make_user(Role.MANAGER, "mgr")
        self.supervisor = make_user(Role.SUPERVISOR, "sup")
        self.driver = make_driver("AL1", license_expiry=today + timedelta(days=10))
        self.safe_driver = make_driver("AL2")  # licence a year away
        self.vehicle = make_vehicle("TN30AL0001", insurance_expiry=today - timedelta(days=2))
        self.safe_vehicle = make_vehicle("TN30AL0002", insurance_expiry=today + timedelta(days=300))
        self.document = document_services.create_document(
            uploaded_by=self.manager, file=pdf(), driver=self.driver,
            document_type="MEDICAL_CERTIFICATE", expiry_date=today + timedelta(days=5),
        )
        document_services.create_document(
            uploaded_by=self.manager, file=pdf(), driver=self.safe_driver,
            document_type="LICENSE", expiry_date=today + timedelta(days=400),
        )

    def test_creates_alerts_for_the_right_people(self):
        counts = send_expiry_alerts(days=30)
        # document: admin + manager + the driver; licence: same three; vehicle: admin + manager
        self.assertEqual(counts, {"documents": 3, "licences": 3, "vehicles": 2})
        events = {
            (n.recipient.username, n.event) for n in Notification.objects.select_related("recipient")
        }
        self.assertIn((self.driver.user.username, "LICENSE_EXPIRING"), events)
        self.assertIn((self.driver.user.username, "DOCUMENT_EXPIRING"), events)
        self.assertIn(("mgr", "VEHICLE_COMPLIANCE_EXPIRING"), events)
        self.assertIn(("adm", "LICENSE_EXPIRING"), events)
        # not for supervisors, not for the driver about vehicles, nothing for compliant items
        self.assertFalse(Notification.objects.filter(recipient=self.supervisor).exists())
        self.assertFalse(Notification.objects.filter(
            recipient=self.driver.user, event="VEHICLE_COMPLIANCE_EXPIRING").exists())
        self.assertFalse(Notification.objects.filter(recipient=self.safe_driver.user).exists())

    def test_message_text(self):
        send_expiry_alerts(days=30)
        vehicle_alert = Notification.objects.filter(event="VEHICLE_COMPLIANCE_EXPIRING").first()
        self.assertIn("TN30AL0001", vehicle_alert.body)
        self.assertIn("insurance", vehicle_alert.body)
        self.assertIn("expired", vehicle_alert.body)
        licence_alert = Notification.objects.filter(event="LICENSE_EXPIRING", recipient=self.manager).first()
        self.assertIn("in 10 day(s)", licence_alert.body)

    def test_running_twice_in_a_week_creates_no_duplicates(self):
        send_expiry_alerts(days=30)
        total = Notification.objects.count()
        self.assertEqual(send_expiry_alerts(days=30), {"documents": 0, "licences": 0, "vehicles": 0})
        self.assertEqual(Notification.objects.count(), total)

    def test_next_week_sends_a_fresh_reminder(self):
        send_expiry_alerts(days=30)
        counts = send_expiry_alerts(days=30, today=self.today + timedelta(days=7))
        self.assertEqual(counts, {"documents": 3, "licences": 3, "vehicles": 2})

    def test_window_limits_results(self):
        counts = send_expiry_alerts(days=7)
        self.assertEqual(counts, {"documents": 3, "licences": 0, "vehicles": 2})  # licence is 10 days away

    def test_inactive_drivers_and_vehicles_are_ignored(self):
        self.driver.status = "INACTIVE"
        self.driver.save()
        self.vehicle.status = "INACTIVE"
        self.vehicle.save()
        self.assertEqual(send_expiry_alerts(days=30), {"documents": 0, "licences": 0, "vehicles": 0})

    def test_driver_reads_their_alert_through_the_api(self):
        send_expiry_alerts(days=30)
        self.auth(self.driver.user)
        resp = self.client.get(reverse("notification-list"), {"event": "LICENSE_EXPIRING"})
        self.assertEqual(resp.data["count"], 1)

    def test_management_command(self):
        out = StringIO()
        call_command("send_expiry_alerts", "--days", "30", stdout=out)
        self.assertIn("documents: 3", out.getvalue())
        self.assertIn("vehicles: 2", out.getvalue())

    def test_retry_command(self):
        out = StringIO()
        call_command("retry_failed_notifications", stdout=out)
        self.assertIn("Retried 0", out.getvalue())


@mock_mode
@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class DocumentVerificationNotificationTests(AuthMixin, APITestCase):
    def setUp(self):
        self.manager = make_user(Role.MANAGER, "mgr")
        self.supervisor = make_user(Role.SUPERVISOR, "sup")
        self.driver = make_driver("DV1")
        self.document = document_services.create_document(
            uploaded_by=self.manager, file=pdf(), driver=self.driver, document_type="LICENSE"
        )

    def test_uploader_is_notified_when_supervisor_verifies(self):
        self.auth(self.supervisor)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(reverse("document-verify", args=[self.document.pk]), {}, format="json")
        self.assertEqual(resp.status_code, 200)
        note = Notification.objects.get(recipient=self.manager, event="DOCUMENT_VERIFIED")
        self.assertIn("verified", note.body)
        self.assertEqual((note.related_type, note.related_id), ("document", self.document.pk))
        self.assertEqual(note.deliveries.get(channel="PUSH").status, "SKIPPED")  # manager has no device

    def test_no_self_notification_when_uploader_verifies(self):
        self.auth(self.manager)
        self.client.post(reverse("document-verify", args=[self.document.pk]), {}, format="json")
        self.assertFalse(Notification.objects.filter(event="DOCUMENT_VERIFIED").exists())

    def test_verification_still_succeeds_if_notification_delivery_breaks(self):
        from unittest.mock import patch

        self.auth(self.supervisor)
        with patch("apps.notifications.channels.PushChannel.send", side_effect=RuntimeError("boom")):
            with self.captureOnCommitCallbacks(execute=True):
                resp = self.client.post(reverse("document-verify", args=[self.document.pk]), {}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data["is_verified"])

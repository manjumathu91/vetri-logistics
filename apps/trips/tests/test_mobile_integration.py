"""Endpoints and fields the mobile app depends on, plus the full four-role workflow driven the way the app drives it."""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.testing import PASSWORD

from .helpers import TripBase


def png(name="p.png"):
    return SimpleUploadedFile(name, b"\x89PNG\r\n\x1a\n" + b"0" * 20, content_type="image/png")


class SummaryAndAvailabilityTests(TripBase):
    def test_supervisor_and_driver_summaries(self):
        trip = self.to_supervisor()
        self.auth(self.supervisor)
        data = self.client.get(reverse("trip-summary")).data
        self.assertEqual((data["assigned"], data["driver_assignment_pending"], data["pending_verification"]), (1, 1, 1))
        trip = self.verified(trip)
        data = self.client.get(reverse("trip-summary")).data
        self.assertEqual((data["driver_assignment_pending"], data["pending_verification"]), (0, 0))
        trip = self.submitted(trip)
        trip = self.manager_approved(trip)
        self.admin_approved(trip)
        self.auth(self.driver.user)
        data = self.client.get(reverse("trip-summary")).data
        self.assertEqual((data["approved"], data["upcoming"], data["active"]), (1, 1, 0))

    def test_available_drivers_for_supervisor_only(self):
        trip = self.to_supervisor()
        url = reverse("driver-available")
        self.auth(self.supervisor)
        resp = self.client.get(url, {"trip": trip.pk})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual({r["employee_code"] for r in resp.data["results"]}, {"T1", "T2"})
        self.assertTrue(all(r["available"] for r in resp.data["results"]))
        self.assertEqual(self.client.get(url).status_code, 400)
        self.auth(self.supervisor2)  # not their trip
        self.assertEqual(self.client.get(url, {"trip": trip.pk}).status_code, 404)
        self.auth(self.driver.user)
        self.assertEqual(self.client.get(url, {"trip": trip.pk}).status_code, 403)

    def test_busy_driver_is_flagged_unavailable(self):
        self.admin_approved()  # driver T1 now blocked on trip 1
        other = self.to_supervisor(supervisor=self.supervisor2)
        self.auth(self.supervisor2)
        rows = {r["employee_code"]: r for r in self.client.get(reverse("driver-available"), {"trip": other.pk}).data["results"]}
        self.assertFalse(rows["T1"]["available"])
        self.assertIn("Already scheduled", rows["T1"]["unavailable_reason"])
        self.assertTrue(rows["T2"]["available"])

    def test_trip_payload_has_contact_fields_and_odometer(self):
        trip = self.verified()
        self.auth(self.supervisor)
        data = self.client.get(reverse("trip-detail", args=[trip.pk])).data
        for key in ("driver_phone", "supervisor_phone", "created_by_phone", "vehicle_odometer_km", "can_start"):
            self.assertIn(key, data)

    def test_has_driver_filter(self):
        self.to_supervisor()
        self.auth(self.supervisor)
        self.assertEqual(self.client.get(reverse("trip-list"), {"has_driver": "true"}).data["count"], 0)
        self.assertEqual(self.client.get(reverse("trip-list"), {"has_driver": "false"}).data["count"], 1)


class DevicePlatformTests(TripBase):
    def test_lowercase_platform_is_accepted(self):
        self.auth(self.driver.user)
        resp = self.client.post(reverse("device-list"), {"token": "ExponentPushToken[abcdefghij]", "platform": "android"}, format="json")
        self.assertIn(resp.status_code, (200, 201), resp.data)
        self.assertEqual(resp.data["platform"], "ANDROID")


@override_settings(NOTIFICATION_MODE="live", EXPO_ACCESS_TOKEN="")
class ExpoPushTests(TripBase):
    def test_expo_tokens_use_the_expo_service(self):
        from unittest import mock

        from apps.notifications.channels import PushChannel
        from apps.notifications.models import DeviceToken, Notification

        DeviceToken.objects.create(user=self.driver.user, token="ExponentPushToken[abcdefghij]", platform="ANDROID")
        note = Notification.objects.create(recipient=self.driver.user, event="TEST", title="T", body="B")

        class Resp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"data":[{"status":"ok"}]}'

        with mock.patch("apps.notifications.channels.urlopen", return_value=Resp()) as m:
            result = PushChannel().send(note)
        self.assertEqual((result.status, result.provider), ("SENT", "expo"))
        self.assertIn("exp.host", m.call_args[0][0].full_url)


class FullWorkflowTests(TripBase):
    """Manager creates -> Supervisor assigns driver, verifies, submits -> Manager approves -> Admin approves ->
    Driver starts, updates, reports an issue + expense, raises SOS, ends, completes -> Supervisor verifies expense."""

    def test_four_role_workflow(self):
        trip = self.admin_approved()
        self.assertTrue(self.refresh(trip).can_start)
        # driver cannot start with a lower odometer
        self.call(trip.driver.user, "trip-start", trip, {"start_odometer_km": -1}, expect=400)
        self.call(trip.driver.user, "trip-start", trip, {"start_odometer_km": 1000}, expect=200)
        # progress update with a photo (multipart, as the app sends it)
        self.auth(trip.driver.user)
        resp = self.client.post(reverse("trip-update-list", args=[trip.pk]), {
            "update_type": "REST_STOP", "location_text": "Salem", "odometer_km": 1100, "notes": "Tea break", "photos": [png()],
        }, format="multipart")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(len(resp.data["attachments"]), 1)
        # mechanical issue then expense with bill
        resp = self.client.post(reverse("mechanical-issue-list"), {
            "trip": trip.pk, "category": "TYRE", "severity": "MINOR", "description": "Tyre burst", "location_text": "NH44",
            "photos": [png()],
        }, format="multipart")
        self.assertEqual(resp.status_code, 201, resp.data)
        issue_id = resp.data["id"]
        self.assertEqual(resp.data["vehicle_registration"], "TN40TR0001")
        resp = self.client.post(reverse("mechanical-expense-list"), {
            "issue": issue_id, "amount": "1500.00", "expense_date": timezone.localdate().isoformat(),  # the API compares local dates
            "repair_details": "New tyre", "bill": SimpleUploadedFile("bill.pdf", b"%PDF-1.4 x", content_type="application/pdf"),
        }, format="multipart")
        self.assertEqual(resp.status_code, 201, resp.data)
        expense_id = resp.data["id"]
        # SOS
        resp = self.client.post(reverse("sos-list"), {"category": "ROAD_ACCIDENT", "description": "Minor hit", "location_text": "NH44",
                                                       "contact_phone": "+919876500111", "trip": trip.pk}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        sos_id = resp.data["id"]
        # supervisor sees issue with current expense, verifies + forwards; cannot approve
        self.auth(self.supervisor)
        issue = self.client.get(reverse("mechanical-issue-detail", args=[issue_id])).data
        self.assertEqual(issue["current_expense"]["id"], expense_id)
        self.assertEqual(self.client.get(reverse("mechanical-issue-list"), {"expense_stage": "DRIVER_SUBMITTED", "expense_status": "PENDING"}).data["count"], 1)
        self.assertEqual(self.client.post(reverse("mechanical-expense-verify", args=[expense_id]), {"remarks": "ok"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(reverse("mechanical-expense-submit-to-manager", args=[expense_id]), {}, format="json").status_code, 200)
        self.assertEqual(self.client.post(reverse("mechanical-expense-approve", args=[expense_id]), {}, format="json").status_code, 403)
        self.assertEqual(self.client.post(reverse("sos-acknowledge", args=[sos_id]), {"note": "On it"}, format="json").status_code, 200)
        # manager approves expense; admin cannot
        self.auth(self.admin)
        self.assertEqual(self.client.post(reverse("mechanical-expense-approve", args=[expense_id]), {}, format="json").status_code, 403)
        self.auth(self.manager)
        self.assertEqual(self.client.post(reverse("mechanical-expense-approve", args=[expense_id]), {"remarks": "fine"}, format="json").status_code, 200)
        # end (ending KM) then complete (report)
        self.call(trip.driver.user, "trip-end", trip, {"end_odometer_km": 1500}, expect=200)
        self.call(trip.driver.user, "trip-complete", trip, {
            "summary": "Delivered all cargo", "cargo_condition": "DELIVERED_OK", "receiver_name": "Ravi", "receiver_phone": "",
            "delivery_notes": "", "delay_reason": "",
        }, expect=200)
        self.assertEqual(self.refresh(trip).status, "COMPLETED")
        # notifications reached the people involved
        self.auth(self.supervisor)
        self.assertGreater(self.client.get(reverse("notification-unread-count")).data["unread"], 0)

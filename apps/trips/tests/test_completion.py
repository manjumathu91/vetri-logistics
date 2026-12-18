from datetime import timedelta

from django.utils import timezone

from apps.notifications.models import Notification
from apps.trips.models import TripCompletionReport

from .helpers import TripBase, future


def report(**over):
    data = {"summary": "Delivered all coils without issues", "cargo_condition": "DELIVERED_OK",
            "receiver_name": "Ravi Kumar", "receiver_phone": "+919876500000",
            "delivery_notes": "Unloaded at gate 2"}
    data.update(over)
    return data


class EndTripTests(TripBase):
    def setUp(self):
        super().setUp()
        self.trip = self.started(km=1000)

    def end(self, km=1350, user=None, trip=None, expect=None):
        return self.call(user or self.driver.user, "trip-end", trip or self.trip, {"end_odometer_km": km}, expect=expect)

    def test_driver_records_ending_reading(self):
        resp = self.end(expect=200)
        self.assertEqual(resp.data["status"], "IN_PROGRESS")  # not completed until the report is filed
        self.assertEqual(resp.data["end_odometer_km"], 1350)
        self.assertEqual(resp.data["distance_travelled_km"], 350)
        self.assertIsNotNone(resp.data["actual_end"])
        self.assertIsNone(resp.data["completed_at"])
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.current_odometer_km, 1350)
        entry = self.refresh(self.trip).history.get(action="ENDED")
        self.assertEqual((entry.stage, entry.actor), ("DRIVER", self.driver.user))
        self.assertIn("350 km", entry.reason)

    def test_ending_reading_validation(self):
        self.call(self.driver.user, "trip-end", self.trip, {}, expect=400)
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": -1}, expect=400)
        resp = self.end(km=900, expect=400)
        self.assertIn("end_odometer_km", resp.data["error"]["details"])
        self.assertIsNone(self.refresh(self.trip).actual_end)
        self.end(km=1000, expect=200)  # zero distance is allowed

    def test_cannot_end_below_a_reading_reported_in_an_update(self):
        self.call(self.driver.user, "trip-update-list", self.trip,
                  {"update_type": "PROGRESS", "odometer_km": 1200, "notes": "Crossed Salem"}, expect=201)
        self.end(km=1100, expect=400)
        self.end(km=1200, expect=200)

    def test_cannot_end_twice(self):
        self.end(expect=200)
        resp = self.end(expect=409)
        self.assertEqual(resp.data["error"]["code"], "invalid_transition")

    def test_cannot_end_before_start(self):
        approved = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        self.end(user=self.driver2.user, trip=approved, expect=409)

    def test_only_assigned_driver_can_end(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.end(user=user, expect=403)
        self.end(user=self.driver2.user, expect=404)
        self.assertIsNone(self.refresh(self.trip).actual_end)


class CompleteTripTests(TripBase):
    def setUp(self):
        super().setUp()
        self.trip = self.started(km=1000)

    def complete(self, user=None, trip=None, expect=None, **over):
        return self.call(user or self.driver.user, "trip-complete", trip or self.trip, report(**over), expect=expect)

    def ended(self, km=1350):
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": km}, expect=200)

    def test_cannot_complete_before_ending_reading(self):
        resp = self.complete(expect=409)
        self.assertIn("ending kilometre", resp.data["error"]["message"])
        self.assertEqual(self.refresh(self.trip).status, "IN_PROGRESS")
        self.assertFalse(TripCompletionReport.objects.exists())

    def test_complete_files_report_and_closes_trip(self):
        self.ended()
        resp = self.complete(expect=200)
        self.assertEqual(resp.data["status"], "COMPLETED")
        # Post-trip workflow: a completed trip now waits for the Supervisor's completion verification.
        self.assertEqual(resp.data["next_action_by"], "SUPERVISOR")
        self.assertFalse(resp.data["can_start"])
        self.assertIsNotNone(resp.data["completed_at"])
        trip = self.refresh(self.trip)
        report_obj = trip.completion_report
        self.assertEqual((report_obj.receiver_name, report_obj.cargo_condition, report_obj.submitted_by),
                         ("Ravi Kumar", "DELIVERED_OK", self.driver.user))
        entry = trip.history.get(action="COMPLETED")
        self.assertEqual((entry.stage, entry.from_status, entry.to_status), ("DRIVER", "IN_PROGRESS", "COMPLETED"))

    def test_notifications(self):
        self.ended()
        self.complete(expect=200)
        for user in (self.supervisor, self.manager, self.admin):
            self.assertTrue(Notification.objects.filter(recipient=user, event="TRIP_COMPLETED").exists(), user)
        self.assertFalse(Notification.objects.filter(recipient=self.driver.user, event="TRIP_COMPLETED").exists())

    def test_validation(self):
        self.ended()
        resp = self.call(self.driver.user, "trip-complete", self.trip, {}, expect=400)
        for field in ("summary", "cargo_condition", "receiver_name"):
            self.assertIn(field, resp.data["error"]["details"])
        self.complete(cargo_condition="LOST_IN_SPACE", expect=400)
        self.complete(receiver_phone="abc", expect=400)
        self.complete(summary="    ", expect=400)
        self.complete(receiver_name="   ", expect=400)
        self.complete(delivered_at=(timezone.now() + timedelta(days=1)).isoformat(), expect=400)
        self.complete(delivered_at=(timezone.now() - timedelta(days=30)).isoformat(), expect=400)
        self.assertEqual(self.refresh(self.trip).status, "IN_PROGRESS")

    def test_cargo_condition_choices_and_delay_reason(self):
        from apps.trips.serializers import CompleteTripSerializer

        choices = set(CompleteTripSerializer().fields["cargo_condition"].choices)
        self.assertEqual(choices, {"DELIVERED_OK", "DELIVERED_DAMAGED", "PARTIALLY_DELIVERED", "REFUSED"})
        self.ended()
        self.complete(cargo_condition="DELIVERED_DAMAGED", delay_reason="Flat tyre near Hosur", expect=200)
        saved = self.refresh(self.trip).completion_report
        self.assertEqual((saved.cargo_condition, saved.delay_reason), ("DELIVERED_DAMAGED", "Flat tyre near Hosur"))

    def test_cannot_complete_twice(self):
        self.ended()
        self.complete(expect=200)
        self.complete(expect=409)
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": 2000}, expect=409)

    def test_only_assigned_driver_can_complete(self):
        self.ended()
        for user in (self.supervisor, self.manager, self.admin):
            self.complete(user=user, expect=403)
        self.complete(user=self.driver2.user, expect=404)
        self.assertEqual(self.refresh(self.trip).status, "IN_PROGRESS")

    def test_cannot_complete_a_trip_that_was_never_started(self):
        approved = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        self.complete(user=self.driver2.user, trip=approved, expect=409)

    def test_completed_trip_is_final(self):
        self.ended()
        self.complete(expect=200)
        self.call(self.manager, "trip-cancel", self.trip, {"reason": "Customer cancelled the order"}, expect=409)
        self.call(self.admin, "trip-admin-reject", self.trip, {"reason": "Too late for this"}, expect=409)
        self.call(self.manager, "trip-detail", self.trip, {"origin": "X"}, method="patch", expect=409)


class CompletionReportTests(TripBase):
    def setUp(self):
        super().setUp()
        trip = self.make_trip(
            scheduled_start=future(days=1).isoformat(), scheduled_end=future(days=1, hours=10).isoformat(),
            supervisor=self.supervisor.pk,
        )
        trip = self.admin_approved(self.manager_approved(self.submitted(self.verified(trip))))
        self.trip = self.started(trip, km=2000)
        self.call(self.driver.user, "trip-update-list", self.trip,
                  {"update_type": "LOCATION", "location_text": "Hosur"}, expect=201)
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": 2400}, expect=200)

    def get(self, user, trip=None, expect=200):
        return self.call(user, "trip-completion-report", trip or self.trip, method="get", expect=expect)

    def test_report_missing_until_completion(self):
        for user in (self.admin, self.manager, self.supervisor, self.driver.user):
            self.get(user, expect=404)

    def test_report_contents_and_computed_figures(self):
        self.call(self.driver.user, "trip-complete", self.trip, report(), expect=200)
        data = self.get(self.manager).data
        self.assertEqual(data["trip_no"], self.trip.trip_no)
        self.assertEqual((data["start_odometer_km"], data["end_odometer_km"], data["distance_travelled_km"]),
                         (2000, 2400, 400))
        self.assertEqual(data["cargo_condition"], "DELIVERED_OK")
        self.assertEqual(data["receiver_name"], "Ravi Kumar")
        self.assertEqual(data["updates_count"], 1)
        self.assertEqual(data["vehicle_registration"], "TN40TR0001")
        self.assertEqual(data["origin"], "Chennai")
        self.assertIsNotNone(data["duration_hours"])
        self.assertLess(data["hours_late"], 0)  # finished long before the scheduled end
        self.assertIsNotNone(data["completed_at"])

    def test_report_without_scheduled_end_has_no_lateness(self):
        plain = self.started(self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk), km=10)
        self.call(self.driver2.user, "trip-end", plain, {"end_odometer_km": 20}, expect=200)
        self.call(self.driver2.user, "trip-complete", plain, report(), expect=200)
        self.assertIsNone(self.get(self.admin, plain).data["hours_late"])

    def test_report_visibility(self):
        self.call(self.driver.user, "trip-complete", self.trip, report(), expect=200)
        for user in (self.admin, self.manager, self.supervisor, self.driver.user):
            self.get(user)
        self.get(self.supervisor2, expect=404)
        self.get(self.driver2.user, expect=404)

    def test_trip_detail_carries_the_end_figures(self):
        self.call(self.driver.user, "trip-complete", self.trip, report(), expect=200)
        data = self.call(self.admin, "trip-detail", self.trip, method="get").data
        self.assertEqual(data["status"], "COMPLETED")
        self.assertEqual(data["distance_travelled_km"], 400)


class FullJourneyTest(TripBase):
    def test_everyone_can_follow_the_driver(self):
        trip = self.started(km=500)
        self.call(self.driver.user, "trip-update-list", trip, {"update_type": "LOCATION", "location_text": "Vellore"}, expect=201)
        self.call(self.driver.user, "trip-update-list", trip,
                  {"update_type": "DELAY", "notes": "Heavy rain", "location_text": "Ambur"}, expect=201)
        self.call(self.driver.user, "trip-end", trip, {"end_odometer_km": 800}, expect=200)
        self.call(self.driver.user, "trip-complete", trip, report(delay_reason="Heavy rain"), expect=200)
        for user in (self.manager, self.supervisor, self.admin):
            updates = self.call(user, "trip-update-list", trip, method="get", expect=200).data
            self.assertEqual(updates["count"], 2)
        history = self.call(self.admin, "trip-approval-history", trip, method="get").data
        self.assertEqual([h["action"] for h in history][-3:], ["STARTED", "ENDED", "COMPLETED"])

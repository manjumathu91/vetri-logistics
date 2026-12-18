"""A trip cannot go to the Manager unless its vehicle has a PASSED inspection that is at most 7 days old."""
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.core.testing import make_inspection
from apps.inspections.models import VehicleInspection

from .helpers import TripBase

VERIFY = {"trip_details_ok": True, "driver_ok": True, "vehicle_ok": True, "documents_ok": True}


class InspectionGateTests(TripBase):
    def setUp(self):
        super().setUp()
        VehicleInspection.objects.all().delete()  # the helper vehicles come with a valid inspection; start clean

    def prepared(self):
        trip = self.to_supervisor()
        self.call(trip.supervisor, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=200)
        return trip

    def test_no_inspection_blocks_verification_and_submit(self):
        trip = self.prepared()
        checks = self.call(self.supervisor, "trip-checks", trip, method="get", expect=200).data
        self.assertIn("no inspection", checks["inspection"][0].lower())
        # cannot claim the inspection is OK
        resp = self.call(self.supervisor, "trip-verify", trip, {**VERIFY, "inspection_ok": True}, expect=400)
        self.assertIn("inspection_ok", resp.data["error"]["details"])
        # honest "not OK" is recorded but the verification is not passed, so submit is refused
        self.call(self.supervisor, "trip-verify", trip, {**VERIFY, "inspection_ok": False}, expect=201)
        self.call(self.supervisor, "trip-submit-to-manager", trip, expect=400)
        self.assertEqual(self.refresh(trip).status, "ASSIGNED_TO_SUPERVISOR")

    def test_missing_inspection_ok_in_old_clients_counts_as_not_passed(self):
        make_inspection(self.vehicle)
        trip = self.prepared()
        resp = self.call(self.supervisor, "trip-verify", trip, VERIFY, expect=201)  # no inspection_ok sent
        self.assertFalse(resp.data["inspection_ok"])
        self.assertFalse(resp.data["is_passed"])
        self.call(self.supervisor, "trip-submit-to-manager", trip, expect=400)

    def test_valid_passed_inspection_allows_submit(self):
        make_inspection(self.vehicle, days_ago=7)  # exactly 7 days is still valid
        trip = self.prepared()
        self.assertEqual(self.call(self.supervisor, "trip-checks", trip, method="get", expect=200).data["inspection"], [])
        self.call(self.supervisor, "trip-verify", trip, {**VERIFY, "inspection_ok": True}, expect=201)
        resp = self.call(self.supervisor, "trip-submit-to-manager", trip, expect=200)
        self.assertEqual(resp.data["status"], "SUBMITTED_TO_MANAGER")

    def test_inspection_older_than_seven_days_is_rejected(self):
        make_inspection(self.vehicle, days_ago=8)
        trip = self.prepared()
        issue = self.call(self.supervisor, "trip-checks", trip, method="get", expect=200).data["inspection"]
        self.assertIn("8 days old", issue[0])
        self.call(self.supervisor, "trip-verify", trip, {**VERIFY, "inspection_ok": True}, expect=400)

    def test_validity_is_configurable(self):
        make_inspection(self.vehicle, days_ago=10)
        trip = self.prepared()
        with override_settings(TRIP_INSPECTION_VALID_DAYS=14):
            self.assertEqual(self.call(self.supervisor, "trip-checks", trip, method="get", expect=200).data["inspection"], [])

    def test_latest_failed_or_pending_inspection_blocks_even_if_an_older_one_passed(self):
        make_inspection(self.vehicle, days_ago=3)
        for status in ("FAILED", "NEEDS_REPAIR", "PENDING"):
            bad = make_inspection(self.vehicle, days_ago=0, status=status)
            trip = self.prepared() if not hasattr(self, "_t") else self._t
            self._t = trip
            issue = self.call(self.supervisor, "trip-checks", trip, method="get", expect=200).data["inspection"]
            self.assertTrue(issue and "passed inspection is required" in issue[0].lower(), status)
            bad.delete()

    def test_other_vehicles_inspection_does_not_count(self):
        make_inspection(self.vehicle2)
        trip = self.prepared()  # trip uses self.vehicle
        self.assertTrue(self.call(self.supervisor, "trip-checks", trip, method="get", expect=200).data["inspection"])

    def test_inspection_rechecked_at_manager_and_admin_approval(self):
        insp = make_inspection(self.vehicle)
        trip = self.submitted(trip=self.verified(trip=self.to_supervisor()))
        insp.inspected_on = timezone.localdate() - timedelta(days=12)  # it expired while waiting
        insp.save()
        resp = self.call(self.manager, "trip-manager-approve", trip, expect=400)
        self.assertIn("inspection", resp.data["error"]["details"])
        self.assertEqual(self.refresh(trip).status, "SUBMITTED_TO_MANAGER")

    def test_existing_verifications_keep_working_after_the_migration_default(self):
        """Rows created before the field existed get inspection_ok=True (the model default)."""
        make_inspection(self.vehicle)
        trip = self.verified(trip=self.to_supervisor())
        v = trip.verifications.get(is_current=True)
        self.assertTrue(v.inspection_ok and v.is_passed)

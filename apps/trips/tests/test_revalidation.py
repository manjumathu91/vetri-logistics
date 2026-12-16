"""Availability and eligibility are re-checked at the Manager's approval and at the Admin's final approval."""
from datetime import timedelta

from django.utils import timezone

from .helpers import TripBase


class ApprovalRevalidationTests(TripBase):
    def expire_licence(self):
        self.driver.license_expiry = timezone.localdate() - timedelta(days=1)
        self.driver.save()

    def restore_licence(self):
        self.driver.license_expiry = timezone.localdate() + timedelta(days=365)
        self.driver.save()

    def test_manager_cannot_approve_when_the_driver_licence_expired_after_submission(self):
        trip = self.submitted()
        self.expire_licence()
        resp = self.call(self.manager, "trip-manager-approve", trip, expect=400)
        self.assertIn("driver", resp.data["error"]["details"])
        self.assertEqual(self.refresh(trip).status, "SUBMITTED_TO_MANAGER")
        self.restore_licence()
        self.call(self.manager, "trip-manager-approve", trip, expect=200)

    def test_admin_cannot_give_final_approval_when_the_driver_became_unavailable(self):
        trip = self.manager_approved()
        self.driver.status = "INACTIVE"
        self.driver.save()
        self.call(self.admin, "trip-admin-approve", trip, expect=400)
        trip = self.refresh(trip)
        self.assertEqual(trip.status, "MANAGER_APPROVED")
        self.assertIsNone(trip.admin_decided_at)
        # nobody was told the trip was approved
        from apps.notifications.models import Notification
        self.assertFalse(Notification.objects.filter(recipient=self.driver.user).exists())
        self.driver.status = "ACTIVE"
        self.driver.save()
        self.call(self.admin, "trip-admin-approve", trip, expect=200)

    def test_admin_cannot_give_final_approval_when_the_vehicle_went_for_maintenance(self):
        trip = self.manager_approved()
        self.vehicle.status = "UNDER_MAINTENANCE"
        self.vehicle.save()
        resp = self.call(self.admin, "trip-admin-approve", trip, expect=400)
        self.assertIn("vehicle", resp.data["error"]["details"])
        self.assertEqual(self.refresh(trip).status, "MANAGER_APPROVED")

    def test_a_trip_can_still_be_returned_for_correction_when_checks_fail(self):
        trip = self.manager_approved()
        self.driver.status = "INACTIVE"
        self.driver.save()
        self.call(self.admin, "trip-admin-reject", trip, {"reason": "Driver no longer available"}, expect=200)
        self.assertEqual(self.refresh(trip).status, "ADMIN_REJECTED")

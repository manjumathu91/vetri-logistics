from datetime import timedelta

from django.utils import timezone

from apps.notifications.models import Notification

from .helpers import TripBase


class StartGuardTests(TripBase):
    """Only the Driver assigned to a trip can start it, and only after Admin final approval."""

    def start(self, trip, user=None, km=1000, expect=None):
        return self.call(user or self.driver.user, "trip-start", trip, {"start_odometer_km": km}, expect=expect)

    def assert_service_refuses_start(self, trip):
        """Defence in depth: even if a trip were reachable, the service itself refuses to start it."""
        from apps.trips import services
        from apps.trips.exceptions import InvalidTransition
        with self.assertRaises(InvalidTransition):
            services.start_trip(self.refresh(trip), actor=self.driver.user, start_odometer_km=1000)
        self.assertNotEqual(self.refresh(trip).status, "IN_PROGRESS")

    def test_manager_approval_alone_never_allows_start(self):
        trip = self.manager_approved()
        # Not yet Admin-approved: the trip is not even visible to the Driver, so it cannot be started.
        self.start(trip, expect=404)
        self.assert_service_refuses_start(trip)
        trip = self.refresh(trip)
        self.assertEqual(trip.status, "MANAGER_APPROVED")
        self.assertIsNone(trip.actual_start)

    def test_cannot_start_before_manager_decision(self):
        for trip in (self.verified(), self.submitted()):
            self.start(trip, expect=404)
            self.assert_service_refuses_start(trip)

    def test_cannot_start_rejected_or_cancelled_trip(self):
        rejected = self.manager_approved()
        self.call(self.admin, "trip-admin-reject", rejected, {"reason": "Customer credit on hold"}, expect=200)
        self.start(rejected, expect=404)
        self.assert_service_refuses_start(rejected)
        approved = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        self.call(self.manager, "trip-cancel", approved, {"reason": "Customer cancelled the order"}, expect=200)
        self.start(approved, user=self.driver2.user, expect=409)  # was approved earlier, so still visible: refused

    def test_driver_starts_after_admin_approval(self):
        trip = self.admin_approved()
        resp = self.start(trip, km=1500, expect=200)
        self.assertEqual(resp.data["status"], "IN_PROGRESS")
        self.assertEqual(resp.data["start_odometer_km"], 1500)
        self.assertIsNotNone(resp.data["actual_start"])
        self.assertFalse(resp.data["can_start"])
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.current_odometer_km, 1500)
        entry = self.refresh(trip).history.get(action="STARTED")
        self.assertEqual((entry.stage, entry.actor, entry.to_status), ("DRIVER", self.driver.user, "IN_PROGRESS"))
        for user in (self.supervisor, self.manager, self.manager2):
            self.assertEqual(Notification.objects.filter(recipient=user, event="TRIP_STARTED").count(), 1, user)
        # Trip start is NOT sent to Admins, to the driver, or to another trip's Supervisor
        for user in (self.admin, self.driver.user, self.supervisor2):
            self.assertFalse(Notification.objects.filter(recipient=user, event="TRIP_STARTED").exists(), user)

    def test_can_start_flag_only_after_admin_approval(self):
        trip = self.make_trip()
        flags = []
        for step in (
            lambda: self.to_supervisor(trip), lambda: self.verified(trip), lambda: self.submitted(trip),
            lambda: self.manager_approved(trip), lambda: self.admin_approved(trip),
        ):
            step()
            flags.append(self.call(self.manager, "trip-detail", trip, method="get").data["can_start"])
        self.assertEqual(flags, [False, False, False, False, True])

    def test_only_the_assigned_driver_can_start(self):
        trip = self.admin_approved()
        self.start(trip, user=self.driver2.user, expect=404)  # other drivers cannot even see the trip
        for user in (self.supervisor, self.manager, self.admin):
            self.start(trip, user=user, expect=403)
        self.assertEqual(self.refresh(trip).status, "ADMIN_APPROVED")

    def test_cannot_start_twice(self):
        trip = self.admin_approved()
        self.start(trip, expect=200)
        self.start(trip, expect=409)

    def test_starting_odometer_validation(self):
        trip = self.admin_approved()
        self.vehicle.current_odometer_km = 5000
        self.vehicle.save()
        resp = self.start(trip, km=4000, expect=400)
        self.assertIn("start_odometer_km", resp.data["error"]["details"])
        self.call(self.driver.user, "trip-start", trip, {}, expect=400)
        self.call(self.driver.user, "trip-start", trip, {"start_odometer_km": -5}, expect=400)
        self.call(self.driver.user, "trip-start", trip, {"start_odometer_km": "abc"}, expect=400)
        self.start(trip, km=5000, expect=200)

    def test_expired_licence_blocks_start(self):
        trip = self.admin_approved()
        self.driver.license_expiry = timezone.localdate() - timedelta(days=1)
        self.driver.save()
        resp = self.start(trip, expect=400)
        self.assertIn("driver", resp.data["error"]["details"])
        self.assertEqual(self.refresh(trip).status, "ADMIN_APPROVED")

    def test_vehicle_under_maintenance_blocks_start(self):
        trip = self.admin_approved()
        self.vehicle.status = "UNDER_MAINTENANCE"
        self.vehicle.save()
        resp = self.start(trip, expect=400)
        self.assertIn("vehicle", resp.data["error"]["details"])

    def test_driver_already_on_another_trip(self):
        trip = self.admin_approved()
        other = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        self.refresh(other)
        from apps.trips.models import Trip

        Trip.objects.filter(pk=other.pk).update(status="IN_PROGRESS", driver=self.driver)
        resp = self.start(trip, expect=400)
        self.assertIn("driver", resp.data["error"]["details"])

    def test_vehicle_already_in_use(self):
        trip = self.admin_approved()
        other = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        from apps.trips.models import Trip

        Trip.objects.filter(pk=other.pk).update(status="IN_PROGRESS", vehicle=self.vehicle)
        resp = self.start(trip, expect=400)
        self.assertIn("vehicle", resp.data["error"]["details"])

    def test_anonymous_cannot_start(self):
        trip = self.admin_approved()
        self.client.credentials()
        resp = self.client.post(f"/api/v1/trips/{trip.pk}/start/", {"start_odometer_km": 10}, format="json")
        self.assertEqual(resp.status_code, 401)

    def test_in_progress_trip_cannot_be_cancelled_or_edited(self):
        trip = self.admin_approved()
        self.start(trip, expect=200)
        self.call(self.manager, "trip-cancel", trip, {"reason": "Customer cancelled the order"}, expect=409)
        self.call(self.manager, "trip-detail", trip, {"origin": "X"}, method="patch", expect=409)
        self.call(self.manager, "trip-assign-supervisor", trip, {"supervisor": self.supervisor2.pk}, expect=409)
        self.call(self.admin, "trip-admin-reject", trip, {"reason": "Too late for this"}, expect=409)


class EndToEndWorkflowTest(TripBase):
    def test_complete_business_workflow(self):
        # 1. Manager creates and assigns to a supervisor
        trip = self.make_trip(supervisor=self.supervisor.pk)
        # 2-4. Supervisor verifies, assigns the driver, submits
        self.call(self.supervisor, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=200)
        self.call(self.supervisor, "trip-verify", trip, {"trip_details_ok": True, "driver_ok": True,
                                                         "vehicle_ok": True, "documents_ok": True, "inspection_ok": True}, expect=201)
        self.call(self.supervisor, "trip-submit-to-manager", trip, expect=200)
        # driver cannot see or start it yet
        self.call(self.driver.user, "trip-start", trip, {"start_odometer_km": 10}, expect=404)
        # 5. Manager approves -> goes to Admin; still cannot start
        self.call(self.manager, "trip-manager-approve", trip, expect=200)
        self.call(self.driver.user, "trip-start", trip, {"start_odometer_km": 10}, expect=404)
        # 6. Admin final approval -> driver can start
        self.call(self.admin, "trip-admin-approve", trip, expect=200)
        resp = self.call(self.driver.user, "trip-start", trip, {"start_odometer_km": 10}, expect=200)
        self.assertEqual(resp.data["status"], "IN_PROGRESS")
        history = self.call(self.admin, "trip-approval-history", trip, method="get").data
        self.assertEqual(
            [(h["stage"], h["action"]) for h in history],
            [("MANAGER", "CREATED"), ("MANAGER", "SUPERVISOR_ASSIGNED"), ("SUPERVISOR", "DRIVER_ASSIGNED"),
             ("SUPERVISOR", "VERIFIED"), ("SUPERVISOR", "SUBMITTED"), ("MANAGER", "APPROVED"),
             ("ADMIN", "APPROVED"), ("DRIVER", "STARTED")],
        )

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.constants import Role
from apps.core.testing import make_user, make_vehicle
from apps.notifications.models import Notification
from apps.trips.models import Trip, TripApprovalHistory

from .helpers import TripBase, future


class TripCreateTests(TripBase):
    def test_manager_creates_trip(self):
        resp = self.call(self.manager, "trip-list", data=self.payload(), expect=201)
        self.assertEqual(resp.data["status"], "CREATED")
        self.assertEqual(resp.data["next_action_by"], "MANAGER")
        self.assertRegex(resp.data["trip_no"], rf"^TRP-{timezone.localdate():%Y}-\d{{5}}$")
        self.assertEqual(resp.data["created_by"], self.manager.pk)
        self.assertEqual(resp.data["round_no"], 1)
        self.assertFalse(resp.data["can_start"])
        trip = Trip.objects.get(pk=resp.data["id"])
        self.assertEqual(trip.history.get().action, "CREATED")

    def test_trip_numbers_are_unique_and_sequential_by_id(self):
        a, b = self.make_trip(), self.make_trip()
        self.assertNotEqual(a.trip_no, b.trip_no)
        self.assertTrue(a.trip_no.endswith(f"{a.pk:05d}"))

    def test_create_with_supervisor_assigns_immediately_and_notifies(self):
        trip = self.make_trip(supervisor=self.supervisor.pk)
        self.assertEqual(trip.status, "ASSIGNED_TO_SUPERVISOR")
        self.assertEqual(trip.supervisor, self.supervisor)
        self.assertEqual(
            list(trip.history.values_list("action", flat=True)), ["CREATED", "SUPERVISOR_ASSIGNED"]
        )
        note = Notification.objects.get(recipient=self.supervisor, event="TRIP_ASSIGNED_TO_SUPERVISOR")
        self.assertIn(trip.trip_no, note.body)
        self.assertEqual((note.related_type, note.related_id), ("trip", trip.pk))

    def test_only_manager_can_create(self):
        for user in (self.admin, self.supervisor, self.driver.user):
            self.call(user, "trip-list", data=self.payload(), expect=403)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/v1/trips/", self.payload(), format="json").status_code, 401)
        self.assertEqual(Trip.objects.count(), 0)

    def test_required_fields(self):
        resp = self.call(self.manager, "trip-list", data={}, expect=400)
        for field in ("origin", "destination", "scheduled_start", "cargo_description", "vehicle"):
            self.assertIn(field, resp.data["error"]["details"])

    def test_validation_rules(self):
        cases = {
            "scheduled_start": self.payload(scheduled_start=(timezone.now() - timedelta(days=1)).isoformat()),
            "scheduled_end": self.payload(scheduled_end=(future() - timedelta(hours=1)).isoformat()),
            "cargo_weight_tons": self.payload(cargo_weight_tons="11.00"),  # capacity is 10 t
            "customer_phone": self.payload(customer_phone="abc"),
            "origin": self.payload(origin="   "),
            "supervisor": self.payload(supervisor=self.manager.pk),
        }
        for field, data in cases.items():
            with self.subTest(field=field):
                resp = self.call(self.manager, "trip-list", data=data, expect=400)
                self.assertIn(field, resp.data["error"]["details"])
        zero = self.call(self.manager, "trip-list", data=self.payload(cargo_weight_tons="0"), expect=400)
        self.assertIn("cargo_weight_tons", zero.data["error"]["details"])

    def test_vehicle_must_be_available(self):
        busy = make_vehicle("TN40TR0099", status="UNDER_MAINTENANCE")
        resp = self.call(self.manager, "trip-list", data=self.payload(vehicle=busy.pk), expect=400)
        self.assertIn("vehicle", resp.data["error"]["details"])

    def test_inactive_supervisor_rejected(self):
        self.supervisor2.is_active = False
        self.supervisor2.save()
        self.call(self.manager, "trip-list", data=self.payload(supervisor=self.supervisor2.pk), expect=400)

    def test_trips_cannot_be_deleted(self):
        trip = self.make_trip()
        self.call(self.manager, "trip-detail", trip, method="delete", expect=405)
        self.call(self.admin, "trip-detail", trip, method="delete", expect=405)


class TripEditTests(TripBase):
    def test_manager_edits_details_while_editable(self):
        trip = self.to_supervisor()
        resp = self.call(self.manager, "trip-detail", trip, {"destination": "Hyderabad", "remarks": "Urgent"},
                         method="patch", expect=200)
        self.assertEqual(resp.data["destination"], "Hyderabad")
        update = trip.history.filter(action="UPDATED").get()
        self.assertIn("destination", update.reason)

    def test_edit_invalidates_current_verification(self):
        trip = self.verified()
        self.assertIsNotNone(self.call(self.manager, "trip-detail", trip, method="get").data["current_verification"])
        self.call(self.manager, "trip-detail", trip, {"cargo_description": "Different cargo"}, method="patch", expect=200)
        resp = self.call(self.manager, "trip-detail", trip, method="get")
        self.assertIsNone(resp.data["current_verification"])
        self.call(trip.supervisor, "trip-submit-to-manager", trip, expect=400)

    def test_unchanged_values_do_not_invalidate(self):
        trip = self.verified()
        self.call(self.manager, "trip-detail", trip, {"origin": trip.origin}, method="patch", expect=200)
        self.assertIsNotNone(self.call(self.manager, "trip-detail", trip, method="get").data["current_verification"])

    def test_cannot_edit_after_submission(self):
        trip = self.submitted()
        resp = self.call(self.manager, "trip-detail", trip, {"origin": "Madurai"}, method="patch", expect=409)
        self.assertEqual(resp.data["error"]["code"], "invalid_transition")

    def test_only_manager_can_edit(self):
        trip = self.to_supervisor()
        for user in (self.admin, self.supervisor, self.driver.user):
            self.call(user, "trip-detail", trip, {"origin": "X"}, method="patch", expect=403)

    def test_capacity_checked_on_edit(self):
        trip = self.make_trip()
        resp = self.call(self.manager, "trip-detail", trip, {"cargo_weight_tons": "50"}, method="patch", expect=400)
        self.assertIn("cargo_weight_tons", resp.data["error"]["details"])


class TripAssignSupervisorTests(TripBase):
    def test_assign_and_history(self):
        trip = self.make_trip()
        resp = self.call(self.manager, "trip-assign-supervisor", trip, {"supervisor": self.supervisor.pk}, expect=200)
        self.assertEqual(resp.data["status"], "ASSIGNED_TO_SUPERVISOR")
        self.assertEqual(resp.data["next_action_by"], "SUPERVISOR")
        self.assertIsNotNone(resp.data["supervisor_assigned_at"])
        entry = trip.history.filter(action="SUPERVISOR_ASSIGNED").get()
        self.assertEqual((entry.stage, entry.actor), ("MANAGER", self.manager))

    def test_only_manager_may_assign(self):
        trip = self.make_trip()
        for user in (self.admin, self.supervisor, self.driver.user):
            self.call(user, "trip-assign-supervisor", trip, {"supervisor": self.supervisor.pk}, expect=403)

    def test_target_must_be_supervisor(self):
        trip = self.make_trip()
        for bad in (self.manager.pk, self.driver.user.pk, 99999):
            resp = self.call(self.manager, "trip-assign-supervisor", trip, {"supervisor": bad}, expect=400)
            self.assertIn("supervisor", resp.data["error"]["details"])

    def test_reassignment_voids_verification_and_notifies_new_supervisor(self):
        trip = self.verified()
        self.call(self.manager, "trip-assign-supervisor", trip, {"supervisor": self.supervisor2.pk}, expect=200)
        trip = self.refresh(trip)
        self.assertEqual(trip.supervisor, self.supervisor2)
        self.assertFalse(trip.verifications.filter(is_current=True).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.supervisor2, event="TRIP_ASSIGNED_TO_SUPERVISOR").exists())
        # the previous supervisor no longer sees or controls the trip
        self.call(self.supervisor, "trip-detail", trip, method="get", expect=404)

    def test_cannot_reassign_once_submitted(self):
        trip = self.submitted()
        self.call(self.manager, "trip-assign-supervisor", trip, {"supervisor": self.supervisor2.pk}, expect=409)


class TripVisibilityTests(TripBase):
    def setUp(self):
        super().setUp()
        self.t_open = self.make_trip()
        self.t_sup1 = self.to_supervisor(supervisor=self.supervisor)
        self.t_sup2 = self.to_supervisor(supervisor=self.supervisor2)
        self.call(self.supervisor, "trip-assign-driver", self.t_sup1, {"driver": self.driver.pk}, expect=200)
        self.call(self.supervisor2, "trip-assign-driver", self.t_sup2, {"driver": self.driver2.pk}, expect=200)

    def ids(self, user, **params):
        self.auth(user)
        from django.urls import reverse

        resp = self.client.get(reverse("trip-list"), params)
        self.assertEqual(resp.status_code, 200, resp.data)
        return {r["id"] for r in resp.data["results"]}

    def test_admin_and_manager_see_everything(self):
        everything = {self.t_open.pk, self.t_sup1.pk, self.t_sup2.pk}
        self.assertEqual(self.ids(self.admin), everything)
        self.assertEqual(self.ids(self.manager), everything)
        self.assertEqual(self.ids(self.manager2), everything)

    def test_supervisor_sees_only_assigned_trips(self):
        self.assertEqual(self.ids(self.supervisor), {self.t_sup1.pk})
        self.assertEqual(self.ids(self.supervisor2), {self.t_sup2.pk})
        self.call(self.supervisor, "trip-detail", self.t_sup2, method="get", expect=404)
        self.call(self.supervisor, "trip-detail", self.t_open, method="get", expect=404)

    def test_driver_sees_only_own_trips_and_only_after_admin_final_approval(self):
        # Assigned by the Supervisor but not yet Admin-approved: not visible to the Driver at all.
        self.assertEqual(self.ids(self.driver.user), set())
        self.assertEqual(self.ids(self.driver2.user), set())
        self.call(self.driver.user, "trip-detail", self.t_sup1, method="get", expect=404)
        self.admin_approved(self.manager_approved(self.submitted(self.verified(self.t_sup1))))
        self.assertEqual(self.ids(self.driver.user), {self.t_sup1.pk})
        self.assertEqual(self.ids(self.driver2.user), set())  # still not driver2's trip, nor approved
        self.call(self.driver.user, "trip-detail", self.t_sup2, method="get", expect=404)

    def test_filters_and_search(self):
        self.assertEqual(self.ids(self.manager, status="CREATED"), {self.t_open.pk})
        self.assertEqual(self.ids(self.manager, status_in="CREATED,ASSIGNED_TO_SUPERVISOR"),
                         {self.t_open.pk, self.t_sup1.pk, self.t_sup2.pk})
        self.assertEqual(self.ids(self.manager, supervisor=self.supervisor.pk), {self.t_sup1.pk})
        self.assertEqual(self.ids(self.manager, driver=self.driver2.pk), {self.t_sup2.pk})
        self.assertEqual(self.ids(self.manager, search=self.t_sup1.trip_no), {self.t_sup1.pk})
        self.assertEqual(self.ids(self.manager, search="Bengaluru"), {self.t_open.pk, self.t_sup1.pk, self.t_sup2.pk})
        far = (timezone.localdate() + timedelta(days=30)).isoformat()
        self.assertEqual(self.ids(self.manager, scheduled_from=far), set())

    def test_pending_my_action(self):
        self.assertEqual(self.ids(self.manager, pending_my_action="true"), {self.t_open.pk})
        self.assertEqual(self.ids(self.supervisor, pending_my_action="true"), {self.t_sup1.pk})
        self.assertEqual(self.ids(self.admin, pending_my_action="true"), set())
        self.admin_approved(self.manager_approved(self.submitted(self.verified(self.t_sup1))))
        self.assertEqual(self.ids(self.admin, pending_my_action="true"), set())
        self.assertEqual(self.ids(self.driver.user, pending_my_action="true"), {self.t_sup1.pk})

    def test_detail_for_driver_hides_nothing_unsafe_but_not_history(self):
        self.admin_approved(self.manager_approved(self.submitted(self.verified(self.t_sup1))))
        self.call(self.driver.user, "trip-detail", self.t_sup1, method="get", expect=200)
        self.call(self.driver.user, "trip-approval-history", self.t_sup1, method="get", expect=403)
        self.call(self.driver.user, "trip-verifications", self.t_sup1, method="get", expect=403)
        self.call(self.driver.user, "trip-checks", self.t_sup1, method="get", expect=403)

from apps.core.constants import Role
from apps.core.testing import make_user
from apps.notifications.models import Notification
from apps.trips.models import Trip

from .helpers import TripBase


def actions(trip):
    return list(trip.history.values_list("action", flat=True))


class SupervisorStageTests(TripBase):
    def test_assign_driver(self):
        trip = self.to_supervisor()
        resp = self.call(self.supervisor, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=200)
        self.assertEqual(resp.data["driver"], self.driver.pk)
        self.assertEqual(resp.data["driver_employee_code"], "T1")
        # Rule: the Driver is NOT notified when the Supervisor picks them; only after the Admin's final approval.
        self.assertFalse(Notification.objects.filter(recipient=self.driver.user).exists())
        self.assertEqual(trip.history.filter(action="DRIVER_ASSIGNED").get().stage, "SUPERVISOR")

    def test_driver_assignment_roles_and_scope(self):
        trip = self.to_supervisor()
        self.call(self.manager, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=403)
        self.call(self.admin, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=403)
        self.call(self.driver.user, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=403)
        self.call(self.supervisor2, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=404)

    def test_driver_must_be_active(self):
        trip = self.to_supervisor()
        self.driver.status = "ON_LEAVE"
        self.driver.save()
        resp = self.call(self.supervisor, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=400)
        self.assertIn("driver", resp.data["error"]["details"])

    def test_changing_driver_voids_verification(self):
        trip = self.verified()
        self.call(self.supervisor, "trip-assign-driver", trip, {"driver": self.driver2.pk}, expect=200)
        self.assertFalse(trip.verifications.filter(is_current=True).exists())
        self.call(self.supervisor, "trip-submit-to-manager", trip, expect=400)

    def test_reassigning_same_driver_keeps_verification(self):
        trip = self.verified()
        self.call(self.supervisor, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=200)
        self.assertTrue(trip.verifications.filter(is_current=True).exists())

    def test_verify_records_passed_checklist(self):
        trip = self.to_supervisor()
        self.call(self.supervisor, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=200)
        resp = self.call(self.supervisor, "trip-verify", trip, {
            "trip_details_ok": True, "driver_ok": True, "vehicle_ok": True, "documents_ok": True, "inspection_ok": True,
            "remarks": "All originals seen"}, expect=201)
        self.assertTrue(resp.data["is_passed"])
        self.assertTrue(resp.data["is_current"])
        self.assertEqual(resp.data["system_checks"]["driver"], [])
        self.assertEqual(trip.history.filter(action="VERIFIED").get().stage, "SUPERVISOR")

    def test_verify_all_four_flags_required(self):
        trip = self.to_supervisor()
        resp = self.call(self.supervisor, "trip-verify", trip, {"trip_details_ok": True}, expect=400)
        for field in ("driver_ok", "vehicle_ok", "documents_ok"):
            self.assertIn(field, resp.data["error"]["details"])

    def test_failed_checklist_is_recorded_but_cannot_be_submitted(self):
        trip = self.to_supervisor()
        self.call(self.supervisor, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=200)
        resp = self.call(self.supervisor, "trip-verify", trip, {
            "trip_details_ok": True, "driver_ok": True, "vehicle_ok": False, "documents_ok": True, "inspection_ok": True,
            "remarks": "Vehicle looks unsafe"}, expect=201)
        self.assertFalse(resp.data["is_passed"])
        err = self.call(self.supervisor, "trip-submit-to-manager", trip, expect=400)
        self.assertIn("verification", err.data["error"]["details"])
        self.assertEqual(self.refresh(trip).status, "ASSIGNED_TO_SUPERVISOR")

    def test_newer_verification_replaces_older_one(self):
        trip = self.to_supervisor()
        self.call(self.supervisor, "trip-assign-driver", trip, {"driver": self.driver.pk}, expect=200)
        bad = {"trip_details_ok": True, "driver_ok": True, "vehicle_ok": False, "documents_ok": True, "inspection_ok": True}
        self.call(self.supervisor, "trip-verify", trip, bad, expect=201)
        self.call(self.supervisor, "trip-verify", trip, {**bad, "vehicle_ok": True}, expect=201)
        self.assertEqual(trip.verifications.filter(is_current=True).count(), 1)
        self.assertEqual(trip.verifications.count(), 2)
        self.call(self.supervisor, "trip-submit-to-manager", trip, expect=200)

    def test_submit_requires_driver(self):
        trip = self.to_supervisor()
        resp = self.call(self.supervisor, "trip-submit-to-manager", trip, expect=400)
        self.assertIn("driver", resp.data["error"]["details"])

    def test_submit_notifies_all_managers(self):
        trip = self.submitted()
        self.assertEqual(trip.status, "SUBMITTED_TO_MANAGER")
        self.assertIsNotNone(trip.submitted_at)
        for manager in (self.manager, self.manager2):
            self.assertTrue(
                Notification.objects.filter(recipient=manager, event="TRIP_SUBMITTED_TO_MANAGER").exists()
            )
        self.assertFalse(Notification.objects.filter(recipient=self.admin, event="TRIP_SUBMITTED_TO_MANAGER").exists())

    def test_only_assigned_supervisor_can_submit(self):
        trip = self.verified()
        for user in (self.manager, self.admin, self.driver.user):
            self.call(user, "trip-submit-to-manager", trip, expect=403)
        self.call(self.supervisor2, "trip-submit-to-manager", trip, expect=404)

    def test_cannot_submit_twice(self):
        trip = self.submitted()
        resp = self.call(self.supervisor, "trip-submit-to-manager", trip, expect=409)
        self.assertEqual(resp.data["error"]["code"], "invalid_transition")

    def test_cannot_verify_after_submission(self):
        trip = self.submitted()
        self.call(self.supervisor, "trip-verify", trip, {"trip_details_ok": True, "driver_ok": True,
                                                         "vehicle_ok": True, "documents_ok": True, "inspection_ok": True}, expect=409)


class ManagerDecisionTests(TripBase):
    def test_manager_approval_moves_trip_to_admin_queue(self):
        trip = self.submitted()
        resp = self.call(self.manager, "trip-manager-approve", trip, {"remarks": "Looks fine"}, expect=200)
        self.assertEqual(resp.data["status"], "MANAGER_APPROVED")
        self.assertEqual(resp.data["next_action_by"], "ADMIN")
        self.assertFalse(resp.data["can_start"])  # manager approval alone never allows starting
        self.assertTrue(Notification.objects.filter(recipient=self.admin, event="TRIP_MANAGER_APPROVED").exists())
        entry = self.refresh(trip).history.filter(action="APPROVED").get()
        self.assertEqual((entry.stage, entry.actor, entry.reason), ("MANAGER", self.manager, "Looks fine"))

    def test_only_manager_can_decide(self):
        trip = self.submitted()
        for user in (self.admin, self.supervisor, self.driver.user):
            self.call(user, "trip-manager-approve", trip, expect=403)
            self.call(user, "trip-manager-reject", trip, {"reason": "not allowed anyway"}, expect=403)
        self.assertEqual(self.refresh(trip).status, "SUBMITTED_TO_MANAGER")

    def test_cannot_approve_trip_that_was_not_submitted(self):
        trip = self.verified()
        resp = self.call(self.manager, "trip-manager-approve", trip, expect=409)
        self.assertEqual(resp.data["error"]["code"], "invalid_transition")
        self.call(self.manager, "trip-manager-reject", trip, {"reason": "no reason needed"}, expect=409)

    def test_cannot_approve_twice(self):
        trip = self.manager_approved()
        self.call(self.manager2, "trip-manager-approve", trip, expect=409)

    def test_rejection_requires_a_real_reason(self):
        trip = self.submitted()
        self.call(self.manager, "trip-manager-reject", trip, {}, expect=400)
        self.call(self.manager, "trip-manager-reject", trip, {"reason": "bad"}, expect=400)
        self.call(self.manager, "trip-manager-reject", trip, {"reason": "     "}, expect=400)
        self.assertEqual(self.refresh(trip).status, "SUBMITTED_TO_MANAGER")

    def test_reject_is_final_with_reason_history_and_notifications(self):
        trip = self.submitted()
        resp = self.call(self.manager, "trip-manager-reject", trip, {"reason": "Wrong vehicle for cargo"}, expect=200)
        self.assertEqual(resp.data["status"], "MANAGER_REJECTED")
        self.assertIsNone(resp.data["next_action_by"])
        entry = self.refresh(trip).history.get(action="REJECTED")
        self.assertEqual((entry.stage, entry.round_no, entry.reason), ("MANAGER", 1, "Wrong vehicle for cargo"))
        for who in (self.supervisor, self.admin):
            note = Notification.objects.get(recipient=who, event="TRIP_MANAGER_REJECTED")
            self.assertIn("Wrong vehicle for cargo", note.body)
        # final: the Supervisor cannot verify or submit it again, and the Manager cannot reject it twice
        self.call(self.supervisor, "trip-submit-to-manager", trip, expect=409)
        self.call(self.manager, "trip-manager-reject", trip, {"reason": "again and again"}, expect=409)
        self.call(self.manager, "trip-manager-request-correction", trip, {"reason": "too late now"}, expect=409)

    def test_request_correction_needs_reason_and_returns_trip_to_supervisor(self):
        trip = self.submitted()
        for bad in ({}, {"reason": "bad"}, {"reason": "     "}):
            self.call(self.manager, "trip-manager-request-correction", trip, bad, expect=400)
        for user in (self.supervisor, self.admin, self.driver.user):
            self.call(user, "trip-manager-request-correction", trip, {"reason": "not allowed anyway"}, expect=403)
        resp = self.call(self.manager, "trip-manager-request-correction", trip,
                         {"reason": "Please change the vehicle"}, expect=200)
        self.assertEqual(resp.data["status"], "MANAGER_CORRECTION")
        self.assertEqual(resp.data["next_action_by"], "SUPERVISOR")
        self.assertEqual(resp.data["round_no"], 2)
        self.assertIsNone(resp.data["current_verification"])
        entry = self.refresh(trip).history.get(action="CORRECTION_REQUESTED")
        self.assertEqual((entry.stage, entry.reason), ("MANAGER", "Please change the vehicle"))
        note = Notification.objects.get(recipient=self.supervisor, event="TRIP_MANAGER_CORRECTION")
        self.assertIn("Please change the vehicle", note.body)

    def test_supervisor_corrects_and_resubmits_after_correction_request(self):
        trip = self.submitted()
        self.call(self.manager, "trip-manager-request-correction", trip, {"reason": "Wrong vehicle for cargo"}, expect=200)
        # supervisor cannot just resubmit: a new verification is needed for the new round
        self.call(self.supervisor, "trip-submit-to-manager", trip, expect=400)
        self.call(self.manager, "trip-detail", trip, {"vehicle": self.vehicle2.pk}, method="patch", expect=200)
        self.call(self.supervisor, "trip-verify", trip, {"trip_details_ok": True, "driver_ok": True,
                                                         "vehicle_ok": True, "documents_ok": True, "inspection_ok": True}, expect=201)
        resp = self.call(self.supervisor, "trip-submit-to-manager", trip, expect=200)
        self.assertEqual(resp.data["status"], "SUBMITTED_TO_MANAGER")
        self.assertEqual(Notification.objects.filter(event="TRIP_SUBMITTED_TO_MANAGER", recipient=self.manager).count(), 2)
        trip = self.refresh(trip)
        self.assertEqual(trip.round_no, 2)
        self.assertEqual(trip.verifications.count(), 2)


class AdminDecisionTests(TripBase):
    def test_admin_cannot_skip_the_manager(self):
        for trip in (self.verified(), self.submitted()):
            self.call(self.admin, "trip-admin-approve", trip, expect=409)
            self.call(self.admin, "trip-admin-reject", trip, {"reason": "skipping manager"}, expect=409)

    def test_final_approval(self):
        trip = self.manager_approved()
        resp = self.call(self.admin, "trip-admin-approve", trip, {"remarks": "Go ahead"}, expect=200)
        self.assertEqual(resp.data["status"], "ADMIN_APPROVED")
        self.assertTrue(resp.data["can_start"])
        self.assertEqual(resp.data["next_action_by"], "DRIVER")
        entry = self.refresh(trip).history.filter(action="APPROVED", stage="ADMIN").get()
        self.assertEqual((entry.actor, entry.reason), (self.admin, "Go ahead"))

    def test_driver_is_notified_only_at_final_approval_exactly_once(self):
        trip = self.manager_approved()
        self.assertFalse(Notification.objects.filter(recipient=self.driver.user).exists())  # before Admin approval
        self.call(self.admin, "trip-admin-approve", trip, expect=200)
        mine = Notification.objects.filter(recipient=self.driver.user)
        self.assertEqual([n.event for n in mine], ["DRIVER_ASSIGNED"])
        self.call(self.admin, "trip-admin-approve", trip, expect=409)  # a repeat cannot create a duplicate
        self.assertEqual(Notification.objects.filter(recipient=self.driver.user).count(), 1)

    def test_final_approval_notifies_driver_supervisor_and_creator_not_the_admin(self):
        self.admin_approved()
        self.assertTrue(Notification.objects.filter(recipient=self.driver.user, event="DRIVER_ASSIGNED").exists())
        for user in (self.supervisor, self.manager):
            self.assertTrue(Notification.objects.filter(recipient=user, event="TRIP_ADMIN_APPROVED").exists(), user)
        self.assertFalse(Notification.objects.filter(recipient=self.admin, event="TRIP_ADMIN_APPROVED").exists())
        self.assertFalse(Notification.objects.filter(recipient=self.manager2, event="TRIP_ADMIN_APPROVED").exists())

    def test_only_admin_can_give_final_decision(self):
        trip = self.manager_approved()
        for user in (self.manager, self.supervisor, self.driver.user):
            self.call(user, "trip-admin-approve", trip, expect=403)
            self.call(user, "trip-admin-reject", trip, {"reason": "not allowed anyway"}, expect=403)
        self.assertEqual(self.refresh(trip).status, "MANAGER_APPROVED")

    def test_admin_rejection_needs_reason_and_is_saved(self):
        trip = self.manager_approved()
        self.call(self.admin, "trip-admin-reject", trip, {"reason": "no"}, expect=400)
        resp = self.call(self.admin, "trip-admin-reject", trip, {"reason": "Customer credit on hold"}, expect=200)
        self.assertEqual(resp.data["status"], "ADMIN_REJECTED")
        self.assertEqual(resp.data["round_no"], 2)
        entry = self.refresh(trip).history.get(action="REJECTED")
        self.assertEqual((entry.stage, entry.actor, entry.reason), ("ADMIN", self.admin, "Customer credit on hold"))
        for user in (self.supervisor, self.manager):
            note = Notification.objects.get(recipient=user, event="TRIP_ADMIN_REJECTED")
            self.assertIn("Customer credit on hold", note.body)

    def test_full_cycle_with_rejections_ends_in_final_approval(self):
        trip = self.manager_approved()
        self.call(self.admin, "trip-admin-reject", trip, {"reason": "Customer credit on hold"}, expect=200)
        # supervisor re-verifies and resubmits, manager approves again, admin approves
        self.call(self.supervisor, "trip-verify", trip, {"trip_details_ok": True, "driver_ok": True,
                                                         "vehicle_ok": True, "documents_ok": True, "inspection_ok": True}, expect=201)
        self.call(self.supervisor, "trip-submit-to-manager", trip, expect=200)
        self.call(self.manager, "trip-manager-approve", trip, expect=200)
        self.call(self.admin, "trip-admin-approve", trip, expect=200)
        trip = self.refresh(trip)
        self.assertEqual(trip.status, "ADMIN_APPROVED")
        self.assertEqual(
            actions(trip),
            ["CREATED", "SUPERVISOR_ASSIGNED", "DRIVER_ASSIGNED", "VERIFIED", "SUBMITTED", "APPROVED",
             "REJECTED", "VERIFIED", "SUBMITTED", "APPROVED", "APPROVED"],
        )
        self.assertEqual([h.round_no for h in trip.history.all()][-1], 2)


class HistoryAndCancelTests(TripBase):
    def test_history_endpoint_roles(self):
        trip = self.manager_approved()
        for user in (self.admin, self.manager, self.supervisor):
            resp = self.call(user, "trip-approval-history", trip, method="get", expect=200)
            self.assertEqual(resp.data[0]["action"], "CREATED")
            self.assertIn("actor_name", resp.data[0])
        self.call(self.driver.user, "trip-approval-history", trip, method="get", expect=403)
        self.call(self.supervisor2, "trip-approval-history", trip, method="get", expect=404)

    def test_history_is_complete_and_ordered(self):
        trip = self.manager_approved()
        resp = self.call(self.admin, "trip-approval-history", trip, method="get", expect=200)
        self.assertEqual([h["action"] for h in resp.data],
                         ["CREATED", "SUPERVISOR_ASSIGNED", "DRIVER_ASSIGNED", "VERIFIED", "SUBMITTED", "APPROVED"])
        self.assertEqual([h["stage"] for h in resp.data],
                         ["MANAGER", "MANAGER", "SUPERVISOR", "SUPERVISOR", "SUPERVISOR", "MANAGER"])
        self.assertEqual(resp.data[-1]["from_status"], "SUBMITTED_TO_MANAGER")
        self.assertEqual(resp.data[-1]["to_status"], "MANAGER_APPROVED")

    def test_verifications_listing(self):
        trip = self.verified()
        resp = self.call(self.manager, "trip-verifications", trip, method="get", expect=200)
        self.assertEqual(len(resp.data), 1)
        self.assertTrue(resp.data[0]["is_passed"])

    def test_manager_and_admin_can_cancel_with_reason(self):
        for canceller in (self.manager, self.admin):
            trip = self.submitted()
            self.call(canceller, "trip-cancel", trip, {"reason": "ab"}, expect=400)
            resp = self.call(canceller, "trip-cancel", trip, {"reason": "Customer cancelled the order"}, expect=200)
            self.assertEqual(resp.data["status"], "CANCELLED")
            entry = self.refresh(trip).history.get(action="CANCELLED")
            self.assertEqual((entry.actor, entry.reason), (canceller, "Customer cancelled the order"))
            self.assertEqual(entry.stage, "ADMIN" if canceller == self.admin else "MANAGER")

    def test_cancel_notifies_the_others(self):
        trip = self.admin_approved()
        self.call(self.manager2, "trip-cancel", trip, {"reason": "Customer cancelled the order"}, expect=200)
        for user in (self.supervisor, self.driver.user, self.manager):
            self.assertTrue(Notification.objects.filter(recipient=user, event="TRIP_CANCELLED").exists(), user)
        self.assertFalse(Notification.objects.filter(recipient=self.manager2, event="TRIP_CANCELLED").exists())

    def test_supervisor_and_driver_cannot_cancel(self):
        trip = self.admin_approved()
        for user in (self.supervisor, self.driver.user):
            self.call(user, "trip-cancel", trip, {"reason": "I want to cancel"}, expect=403)

    def test_cancelled_trip_is_dead(self):
        trip = self.submitted()
        self.call(self.manager, "trip-cancel", trip, {"reason": "Customer cancelled the order"}, expect=200)
        self.call(self.manager, "trip-cancel", trip, {"reason": "Cancel it again please"}, expect=409)
        self.call(self.manager, "trip-manager-approve", trip, expect=409)
        self.call(self.admin, "trip-admin-approve", trip, expect=409)
        self.call(self.manager, "trip-assign-supervisor", trip, {"supervisor": self.supervisor2.pk}, expect=409)
        self.call(self.manager, "trip-detail", trip, {"origin": "X"}, method="patch", expect=409)
        self.assertEqual(self.refresh(trip).status, "CANCELLED")

    def test_cancelled_trip_no_longer_blocks_the_driver(self):
        first = self.submitted()
        self.call(self.manager, "trip-cancel", first, {"reason": "Customer cancelled the order"}, expect=200)
        second = self.verified(self.to_supervisor(supervisor=self.supervisor2))  # same driver and time slot
        self.assertEqual(second.status, "ASSIGNED_TO_SUPERVISOR")

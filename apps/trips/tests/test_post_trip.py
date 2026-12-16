"""Post-trip workflow (steps 8-10): Driver completes -> Supervisor verifies -> Manager reviews -> Admin closes."""
from apps.notifications.models import Notification

from .helpers import TripBase

OK = {"information_ok": True, "cargo_ok": True, "attachments_ok": True, "remarks": "All checked with the driver"}


class PostTripBase(TripBase):
    def setUp(self):
        super().setUp()
        self.trip = self.started(km=1000)
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": 1300}, expect=200)
        self.call(self.driver.user, "trip-complete", self.trip,
                  {"summary": "Delivered all coils", "cargo_condition": "DELIVERED_OK", "receiver_name": "Ravi"},
                  expect=200)

    def status(self):
        return self.refresh(self.trip).status

    def submit_completion(self):
        return self.call(self.supervisor, "trip-verify-completion", self.trip, OK, expect=200)

    def manager_ok(self):
        self.submit_completion()
        return self.call(self.manager, "trip-manager-approve-completion", self.trip, {}, expect=200)


class CompletionHappyPathTests(PostTripBase):
    def test_full_chain_to_closed_with_history(self):
        self.assertEqual(self.status(), "COMPLETED")
        resp = self.submit_completion()
        self.assertEqual(resp.data["status"], "COMPLETION_SUBMITTED")
        self.assertTrue(resp.data["current_completion_verification"]["is_passed"])
        resp = self.call(self.manager, "trip-manager-approve-completion", self.trip, {}, expect=200)
        self.assertEqual(resp.data["status"], "COMPLETION_APPROVED")
        resp = self.call(self.admin, "trip-admin-close", self.trip, {"remarks": "Closed"}, expect=200)
        self.assertEqual(resp.data["status"], "CLOSED")
        self.assertIsNotNone(resp.data["closed_at"])
        actions = list(self.refresh(self.trip).history.values_list("action", flat=True))
        self.assertEqual(actions[-3:], ["COMPLETION_VERIFIED", "COMPLETION_APPROVED", "CLOSED"])

    def test_notifications_go_to_the_next_role_once(self):
        self.submit_completion()
        self.assertTrue(Notification.objects.filter(event="COMPLETION_SUBMITTED", recipient=self.manager).exists())
        self.manager_ok_after_submit = self.call(self.manager, "trip-manager-approve-completion", self.trip, {}, expect=200)
        self.assertTrue(Notification.objects.filter(event="COMPLETION_APPROVED", recipient=self.admin).exists())
        self.call(self.admin, "trip-admin-close", self.trip, {}, expect=200)
        self.assertTrue(Notification.objects.filter(event="TRIP_CLOSED", recipient=self.supervisor).exists())
        self.assertEqual(Notification.objects.filter(event="COMPLETION_SUBMITTED", recipient=self.manager).count(), 1)

    def test_driver_still_sees_the_trip_in_every_completion_state(self):
        for step in range(3):
            resp = self.call(self.driver.user, "trip-detail", self.trip, method="get", expect=200)
            self.assertEqual(resp.data["id"], self.trip.pk)
            if step == 0:
                self.submit_completion()
            elif step == 1:
                self.call(self.manager, "trip-manager-approve-completion", self.trip, {}, expect=200)
        self.call(self.admin, "trip-admin-close", self.trip, {}, expect=200)
        self.call(self.driver.user, "trip-detail", self.trip, method="get", expect=200)

    def test_summary_and_reports_count_every_completion_state_as_completed(self):
        self.manager_ok()
        resp = self.call(self.driver.user, "trip-summary", method="get", expect=200)
        self.assertEqual(resp.data["completed"], 1)


class CompletionRulesTests(PostTripBase):
    def test_only_the_assigned_supervisor_can_verify(self):
        for user in (self.manager, self.admin, self.driver.user):
            self.call(user, "trip-verify-completion", self.trip, OK, expect=403)
        self.call(self.supervisor2, "trip-verify-completion", self.trip, OK, expect=404)
        self.assertEqual(self.status(), "COMPLETED")

    def test_failed_check_cannot_be_submitted(self):
        bad = {**OK, "cargo_ok": False, "remarks": "Two coils damaged"}
        self.call(self.supervisor, "trip-verify-completion", self.trip, bad, expect=400)
        self.call(self.supervisor, "trip-verify-completion", self.trip, {**bad, "remarks": ""}, expect=400)
        self.assertEqual(self.status(), "COMPLETED")

    def test_wrong_status_is_rejected(self):
        self.call(self.manager, "trip-manager-approve-completion", self.trip, {}, expect=409)
        self.call(self.admin, "trip-admin-close", self.trip, {}, expect=409)
        self.submit_completion()
        self.call(self.supervisor, "trip-verify-completion", self.trip, OK, expect=409)  # cannot verify twice
        self.call(self.admin, "trip-admin-close", self.trip, {}, expect=409)  # manager has not approved yet

    def test_role_separation(self):
        self.submit_completion()
        for user in (self.admin, self.supervisor, self.driver.user):
            self.call(user, "trip-manager-approve-completion", self.trip, {}, expect=403)
        self.call(self.manager, "trip-manager-approve-completion", self.trip, {}, expect=200)
        for user in (self.manager, self.supervisor, self.driver.user):
            self.call(user, "trip-admin-close", self.trip, {}, expect=403)

    def test_closed_is_final(self):
        self.manager_ok()
        self.call(self.admin, "trip-admin-close", self.trip, {}, expect=200)
        self.call(self.admin, "trip-admin-close", self.trip, {}, expect=409)
        self.call(self.admin, "trip-admin-return-completion", self.trip, {"reason": "Too late now"}, expect=409)
        self.call(self.manager, "trip-cancel", self.trip, {"reason": "Cancel it please"}, expect=409)


class CompletionReturnTests(PostTripBase):
    def test_manager_return_needs_a_reason_and_goes_back_to_the_supervisor(self):
        self.submit_completion()
        self.call(self.manager, "trip-manager-return-completion", self.trip, {"reason": "x"}, expect=400)
        resp = self.call(self.manager, "trip-manager-return-completion", self.trip,
                         {"reason": "Receiver signature is missing"}, expect=200)
        self.assertEqual(resp.data["status"], "COMPLETION_RETURNED")
        self.assertEqual(resp.data["next_action_by"], "SUPERVISOR")
        self.assertIsNone(resp.data["current_completion_verification"])
        self.assertTrue(Notification.objects.filter(event="COMPLETION_RETURNED", recipient=self.supervisor).exists())

    def test_supervisor_can_resubmit_and_everything_notifies_again(self):
        self.submit_completion()
        self.call(self.manager, "trip-manager-return-completion", self.trip, {"reason": "Photos are unclear"}, expect=200)
        self.assertEqual(self.refresh(self.trip).completion_round, 2)
        self.submit_completion()
        self.assertEqual(self.status(), "COMPLETION_SUBMITTED")
        self.assertEqual(Notification.objects.filter(event="COMPLETION_SUBMITTED", recipient=self.manager).count(), 2)
        resp = self.call(self.manager, "trip-completion-verifications", self.trip, method="get", expect=200)
        self.assertEqual([r["is_current"] for r in resp.data], [True, False])

    def test_admin_return_goes_to_the_supervisor_and_is_recorded(self):
        self.manager_ok()
        resp = self.call(self.admin, "trip-admin-return-completion", self.trip,
                         {"reason": "Expense bills not attached"}, expect=200)
        self.assertEqual(resp.data["status"], "COMPLETION_RETURNED")
        last = self.refresh(self.trip).history.last()
        self.assertEqual((last.stage, last.action, last.reason), ("ADMIN", "COMPLETION_RETURNED",
                                                                   "Expense bills not attached"))
        self.submit_completion()
        self.assertEqual(self.status(), "COMPLETION_SUBMITTED")

    def test_history_is_append_only_across_rounds(self):
        self.submit_completion()
        self.call(self.manager, "trip-manager-return-completion", self.trip, {"reason": "Check the odometer"}, expect=200)
        self.submit_completion()
        n = self.refresh(self.trip).history.filter(action__in=("COMPLETION_VERIFIED", "COMPLETION_RETURNED")).count()
        self.assertEqual(n, 3)

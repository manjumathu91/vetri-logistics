from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.mechanical.models import ExpenseAttachment, MechanicalExpense
from apps.notifications.models import Notification

from .helpers import MechBase, bill, png


class SubmitExpenseTests(MechBase):
    def setUp(self):
        super().setUp()
        self.issue_id = self.make_issue()

    def test_driver_submits_expense_with_bill_and_photos(self):
        resp = self.api(self.driver.user, "post", "mechanical-expense-list",
                        self.expense_payload(self.issue_id, photos=[png("a.png"), png("b.png")],
                                             mechanic=self.mechanic.pk),
                        fmt="multipart", expect=201)
        self.assertEqual(resp.data["status"], "PENDING")
        self.assertEqual(resp.data["stage"], "DRIVER_SUBMITTED")
        self.assertEqual(resp.data["next_action_by"], "SUPERVISOR")
        self.assertEqual(Decimal(resp.data["amount"]), Decimal("4500.00"))
        self.assertEqual(resp.data["version"], 1)
        self.assertEqual(resp.data["trip_no"], self.trip.trip_no)
        self.assertEqual(resp.data["mechanic_directory_name"], "Selvam Garage")
        kinds = sorted(a["kind"] for a in resp.data["attachments"])
        self.assertEqual(kinds, ["BILL", "PHOTO", "PHOTO"])
        history = self.expense(resp.data["id"]).history.get()
        self.assertEqual((history.action, history.actor), ("SUBMITTED", self.driver.user))

    def test_only_supervisor_is_notified_at_submission(self):
        self.make_expense(self.issue_id)
        note = Notification.objects.get(recipient=self.supervisor, event="EXPENSE_SUBMITTED")
        self.assertIn("Rs 4500.00", note.body)
        self.assertFalse(Notification.objects.filter(event="EXPENSE_SUBMITTED", recipient=self.manager).exists())
        self.assertFalse(Notification.objects.filter(event="EXPENSE_SUBMITTED", recipient=self.admin).exists())

    def test_bill_is_required(self):
        resp = self.api(self.driver.user, "post", "mechanical-expense-list",
                        self.expense_payload(self.issue_id, bill=None), fmt="multipart", expect=400)
        self.assertIn("bill", resp.data["error"]["details"])
        self.assertEqual(MechanicalExpense.objects.count(), 0)

    def test_validation_rules(self):
        today = timezone.localdate()
        cases = {
            "amount": {"amount": "0"},
            "repair_details": {"repair_details": "ok"},
            "expense_date": {"expense_date": (today + timedelta(days=1)).isoformat()},
            "bill": {"bill": SimpleUploadedFile("bill.exe", b"MZ")},
            "photos": {"photos": [bill("scan.pdf")]},  # photos must be images
            "issue": {"issue": 99999},
        }
        for field, over in cases.items():
            with self.subTest(field=field):
                resp = self.api(self.driver.user, "post", "mechanical-expense-list",
                                self.expense_payload(self.issue_id, **over), fmt="multipart", expect=400)
                self.assertIn(field, resp.data["error"]["details"])
        self.api(self.driver.user, "post", "mechanical-expense-list",
                 self.expense_payload(self.issue_id, amount="-5"), fmt="multipart", expect=400)
        self.api(self.driver.user, "post", "mechanical-expense-list",
                 self.expense_payload(self.issue_id, amount="12345678901"), fmt="multipart", expect=400)
        self.assertEqual(MechanicalExpense.objects.count(), 0)

    def test_expense_date_cannot_precede_the_trip(self):
        resp = self.api(self.driver.user, "post", "mechanical-expense-list",
                        self.expense_payload(self.issue_id, expense_date=(timezone.localdate() - timedelta(days=3)).isoformat()),
                        fmt="multipart", expect=400)
        self.assertIn("expense_date", resp.data["error"]["details"])

    def test_pdf_and_image_bills_are_accepted(self):
        self.make_expense(self.issue_id, bill_number="A1", bill=bill("b.pdf"))
        self.make_expense(self.issue_id, bill_number="A2", bill=png("b.png"))

    def test_duplicate_bill_number_rejected_while_active(self):
        self.make_expense(self.issue_id, bill_number="DUP-1")
        resp = self.api(self.driver.user, "post", "mechanical-expense-list",
                        self.expense_payload(self.issue_id, bill_number="dup-1"), fmt="multipart", expect=400)
        self.assertIn("bill_number", resp.data["error"]["details"])

    def test_blank_bill_numbers_never_clash(self):
        self.make_expense(self.issue_id, bill_number="")
        self.make_expense(self.issue_id, bill_number="")

    def test_cannot_use_someone_elses_issue(self):
        resp = self.api(self.driver2.user, "post", "mechanical-expense-list",
                        self.expense_payload(self.issue_id), fmt="multipart", expect=400)
        self.assertIn("issue", resp.data["error"]["details"])

    def test_only_drivers_submit(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.api(user, "post", "mechanical-expense-list", self.expense_payload(self.issue_id),
                     fmt="multipart", expect=403)
        self.assertEqual(MechanicalExpense.objects.count(), 0)

    def test_allowed_after_trip_completion_for_late_bills(self):
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": 1300}, expect=200)
        self.call(self.driver.user, "trip-complete", self.trip, {
            "summary": "Delivered all coils", "cargo_condition": "DELIVERED_OK", "receiver_name": "Ravi"}, expect=200)
        self.make_expense(self.issue_id)  # paperwork may arrive after delivery

    def test_trip_that_never_started_is_rejected(self):
        approved = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        # a doctored issue cannot exist on it (issues need IN_PROGRESS), so expense is blocked by issue lookup
        resp = self.api(self.driver2.user, "post", "mechanical-expense-list",
                        self.expense_payload(self.issue_id), fmt="multipart", expect=400)
        self.assertIn("issue", resp.data["error"]["details"])
        self.assertEqual(approved.status, "ADMIN_APPROVED")

    def test_amount_must_be_positive_in_the_database_too(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            MechanicalExpense.objects.create(
                issue_id=self.issue_id, trip=self.trip, submitted_by=self.driver.user,
                repair_details="x", amount=Decimal("0"), expense_date=timezone.localdate())


class AddFilesTests(MechBase):
    def setUp(self):
        super().setUp()
        self.eid = self.make_expense()

    def test_driver_adds_photo_before_verification(self):
        resp = self.api(self.driver.user, "post", "mechanical-expense-add-files",
                        {"kind": "PHOTO", "files": [png()]}, fmt="multipart", pk=self.eid, expect=200)
        self.assertEqual(len(resp.data["attachments"]), 2)

    def test_second_bill_page(self):
        self.api(self.driver.user, "post", "mechanical-expense-add-files",
                 {"kind": "BILL", "files": [bill("page2.pdf")]}, fmt="multipart", pk=self.eid, expect=200)
        self.assertEqual(self.expense(self.eid).attachments.filter(kind="BILL").count(), 2)

    def test_validation(self):
        self.api(self.driver.user, "post", "mechanical-expense-add-files", {"kind": "PHOTO", "files": [bill()]},
                 fmt="multipart", pk=self.eid, expect=400)  # a PDF is not a photo
        self.api(self.driver.user, "post", "mechanical-expense-add-files", {"kind": "OTHER", "files": [png()]},
                 fmt="multipart", pk=self.eid, expect=400)
        self.api(self.driver.user, "post", "mechanical-expense-add-files", {"kind": "PHOTO"},
                 fmt="multipart", pk=self.eid, expect=400)

    def test_frozen_once_verified(self):
        self.verify_expense(self.eid)
        self.api(self.driver.user, "post", "mechanical-expense-add-files", {"kind": "PHOTO", "files": [png()]},
                 fmt="multipart", pk=self.eid, expect=409)

    def test_only_the_submitting_driver(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.api(user, "post", "mechanical-expense-add-files", {"kind": "PHOTO", "files": [png()]},
                     fmt="multipart", pk=self.eid, expect=403)
        self.api(self.driver2.user, "post", "mechanical-expense-add-files", {"kind": "PHOTO", "files": [png()]},
                 fmt="multipart", pk=self.eid, expect=404)


class SupervisorStageTests(MechBase):
    def setUp(self):
        super().setUp()
        self.eid = self.make_expense()

    def test_verify_then_submit_to_manager(self):
        resp = self.api(self.supervisor, "post", "mechanical-expense-verify", {"remarks": "Bill matches the repair"},
                        pk=self.eid, expect=200)
        self.assertEqual((resp.data["status"], resp.data["stage"]), ("PENDING", "SUPERVISOR_VERIFIED"))
        self.assertEqual(resp.data["verified_by"], self.supervisor.pk)
        self.assertEqual(resp.data["verification_remarks"], "Bill matches the repair")
        self.assertEqual(resp.data["next_action_by"], "SUPERVISOR")
        resp = self.api(self.supervisor, "post", "mechanical-expense-submit-to-manager", {}, pk=self.eid, expect=200)
        self.assertEqual((resp.data["status"], resp.data["stage"]), ("PENDING", "SUBMITTED_TO_MANAGER"))
        self.assertEqual(resp.data["next_action_by"], "MANAGER")
        self.assertIsNotNone(resp.data["submitted_to_manager_at"])

    def test_all_managers_are_notified_on_submission(self):
        self.verify_expense(self.eid)
        self.to_manager(self.eid)
        for manager in (self.manager, self.manager2):
            self.assertTrue(Notification.objects.filter(recipient=manager, event="EXPENSE_SUBMITTED_TO_MANAGER").exists())
        self.assertFalse(Notification.objects.filter(recipient=self.admin, event="EXPENSE_SUBMITTED_TO_MANAGER").exists())

    def test_steps_cannot_be_skipped_or_repeated(self):
        self.to_manager(self.eid, expect=409)  # not verified yet
        self.verify_expense(self.eid)
        self.verify_expense(self.eid, expect=409)
        self.to_manager(self.eid)
        self.to_manager(self.eid, expect=409)
        self.verify_expense(self.eid, expect=409)

    def test_only_the_assigned_supervisor(self):
        for user in (self.manager, self.admin, self.driver.user):
            self.verify_expense(self.eid, user=user, expect=403)
            self.to_manager(self.eid, user=user, expect=403)
        self.verify_expense(self.eid, user=self.supervisor2, expect=404)
        self.assertEqual(self.expense(self.eid).stage, "DRIVER_SUBMITTED")

    def test_verification_needs_a_bill(self):
        ExpenseAttachment.objects.filter(expense_id=self.eid, kind="BILL").delete()
        resp = self.verify_expense(self.eid, expect=400)
        self.assertIn("bill", resp.data["error"]["details"])

    def test_history_records_each_step(self):
        self.verify_expense(self.eid)
        self.to_manager(self.eid)
        resp = self.api(self.supervisor, "get", "mechanical-expense-history", pk=self.eid, expect=200)
        self.assertEqual([h["action"] for h in resp.data], ["SUBMITTED", "VERIFIED", "SUBMITTED_TO_MANAGER"])
        self.assertEqual([h["stage_after"] for h in resp.data],
                         ["DRIVER_SUBMITTED", "SUPERVISOR_VERIFIED", "SUBMITTED_TO_MANAGER"])


class ManagerDecisionTests(MechBase):
    def setUp(self):
        super().setUp()
        self.eid = self.pending_at_manager()

    def decide(self, user, action, data=None, expect=None):
        return self.api(user, "post", f"mechanical-expense-{action}", data or {}, pk=self.eid, expect=expect)

    def test_manager_approves(self):
        resp = self.decide(self.manager, "approve", {"remarks": "Genuine repair"}, expect=200)
        self.assertEqual(resp.data["status"], "APPROVED")
        self.assertEqual(resp.data["decided_by"], self.manager.pk)
        self.assertEqual(resp.data["decision_remarks"], "Genuine repair")
        self.assertIsNotNone(resp.data["decided_at"])
        self.assertIsNone(resp.data["next_action_by"])
        for user in (self.driver.user, self.supervisor):
            self.assertTrue(Notification.objects.filter(recipient=user, event="EXPENSE_APPROVED").exists(), user)
        self.assertFalse(Notification.objects.filter(recipient=self.manager, event="EXPENSE_APPROVED").exists())

    def test_any_manager_can_decide(self):
        self.decide(self.manager2, "approve", expect=200)

    def test_manager_rejects_with_reason(self):
        self.decide(self.manager, "reject", {}, expect=400)
        self.decide(self.manager, "reject", {"reason": "bad"}, expect=400)
        resp = self.decide(self.manager, "reject", {"reason": "Bill amount does not match the repair"}, expect=200)
        self.assertEqual(resp.data["status"], "REJECTED")
        self.assertEqual(resp.data["decision_remarks"], "Bill amount does not match the repair")
        self.assertEqual(resp.data["next_action_by"], "DRIVER")
        note = Notification.objects.get(recipient=self.driver.user, event="EXPENSE_REJECTED")
        self.assertIn("Bill amount does not match the repair", note.body)
        history = self.expense(self.eid).history.last()
        self.assertEqual((history.action, history.reason), ("REJECTED", "Bill amount does not match the repair"))

    def test_admin_cannot_approve_or_reject(self):
        self.decide(self.admin, "approve", expect=403)
        self.decide(self.admin, "reject", {"reason": "Admin trying to reject"}, expect=403)
        expense = self.expense(self.eid)
        self.assertEqual((expense.status, expense.stage), ("PENDING", "SUBMITTED_TO_MANAGER"))
        self.assertIsNone(expense.decided_by)

    def test_supervisor_and_driver_cannot_decide(self):
        for user in (self.supervisor, self.driver.user):
            self.decide(user, "approve", expect=403)
            self.decide(user, "reject", {"reason": "Not my decision to make"}, expect=403)
        self.assertEqual(self.expense(self.eid).status, "PENDING")

    def test_cannot_decide_before_it_reaches_the_manager(self):
        early = self.make_expense(bill_number="EARLY-1")
        for action, data in (("approve", {}), ("reject", {"reason": "Too early for this"})):
            self.api(self.manager, "post", f"mechanical-expense-{action}", data, pk=early, expect=409)
        self.verify_expense(early)
        self.api(self.manager, "post", "mechanical-expense-approve", {}, pk=early, expect=409)

    def test_decision_is_final(self):
        self.decide(self.manager, "approve", expect=200)
        self.decide(self.manager, "approve", expect=409)
        self.decide(self.manager2, "reject", {"reason": "Changing my mind now"}, expect=409)
        self.assertEqual(self.expense(self.eid).status, "APPROVED")

    def test_expense_decision_does_not_touch_trip_approval(self):
        before = self.refresh(self.trip).status
        self.decide(self.manager, "approve", expect=200)
        self.assertEqual(self.refresh(self.trip).status, before)
        self.assertFalse(self.refresh(self.trip).history.filter(action="APPROVED", stage="ADMIN", reason__icontains="expense").exists())


class ResubmitTests(MechBase):
    def setUp(self):
        super().setUp()
        self.issue_id = self.make_issue()
        self.eid = self.make_expense(self.issue_id, bill_number="R-1")
        self.verify_expense(self.eid)
        self.to_manager(self.eid)
        self.api(self.manager, "post", "mechanical-expense-reject", {"reason": "Amount is not supported by the bill"},
                 pk=self.eid, expect=200)

    def resubmit(self, user=None, pk=None, data=None, expect=None, fmt="multipart"):
        return self.api(user or self.driver.user, "post", "mechanical-expense-resubmit", data or {}, fmt=fmt,
                        pk=pk or self.eid, expect=expect)

    def test_creates_new_pending_version_and_keeps_the_old_record(self):
        resp = self.resubmit(data={"amount": "3800.00"}, expect=201)
        new_id = resp.data["id"]
        self.assertNotEqual(new_id, self.eid)
        self.assertEqual((resp.data["status"], resp.data["stage"], resp.data["version"]),
                         ("PENDING", "DRIVER_SUBMITTED", 2))
        self.assertEqual(resp.data["previous"], self.eid)
        self.assertEqual(Decimal(resp.data["amount"]), Decimal("3800.00"))
        self.assertEqual(resp.data["bill_number"], "R-1")  # same bill number allowed: old one is rejected
        old = self.expense(self.eid)
        self.assertEqual(old.status, "REJECTED")
        self.assertEqual(old.decision_remarks, "Amount is not supported by the bill")
        self.assertEqual(self.api(self.manager, "get", "mechanical-expense-detail", pk=self.eid).data["has_newer_version"], True)
        self.assertEqual(self.api(self.manager, "get", "mechanical-expense-detail", pk=new_id).data["has_newer_version"], False)

    def test_previous_files_are_carried_over(self):
        resp = self.resubmit(data={"amount": "3800.00"}, expect=201)
        self.assertEqual([a["kind"] for a in resp.data["attachments"]], ["BILL"])
        self.api(self.manager, "get", "mechanical-expense-attachment-download", pk=resp.data["id"],
                 attachment_id=resp.data["attachments"][0]["id"], expect=200)

    def test_new_bill_replaces_the_old_one(self):
        resp = self.resubmit(data={"bill": bill("corrected.pdf"), "photos": [png()]}, expect=201)
        self.assertEqual(sorted(a["kind"] for a in resp.data["attachments"]), ["BILL", "PHOTO"])
        self.assertEqual(self.expense(resp.data["id"]).attachments.get(kind="BILL").original_filename, "corrected.pdf")

    def test_resubmission_notifies_supervisor_and_restarts_the_chain(self):
        new_id = self.resubmit(data={"amount": "3800.00"}, expect=201).data["id"]
        self.assertEqual(Notification.objects.filter(recipient=self.supervisor, event="EXPENSE_SUBMITTED").count(), 2)
        self.verify_expense(new_id)
        self.to_manager(new_id)
        resp = self.api(self.manager, "post", "mechanical-expense-approve", {}, pk=new_id, expect=200)
        self.assertEqual(resp.data["status"], "APPROVED")
        history = self.api(self.admin, "get", "mechanical-expense-history", pk=new_id, expect=200).data
        self.assertEqual([h["action"] for h in history], ["RESUBMITTED", "VERIFIED", "SUBMITTED_TO_MANAGER", "APPROVED"])

    def test_rules(self):
        self.resubmit(data={"amount": "0"}, expect=400)
        self.resubmit(data={"repair_details": "no"}, expect=400)
        self.resubmit(data={"expense_date": (timezone.localdate() + timedelta(days=2)).isoformat()}, expect=400)
        self.resubmit(data={"bill": SimpleUploadedFile("x.exe", b"MZ")}, expect=400)
        self.resubmit(expect=201)  # an unchanged resubmission is accepted
        self.resubmit(expect=409)  # but only once

    def test_only_rejected_expenses_can_be_resubmitted(self):
        pending = self.make_expense(self.issue_id, bill_number="P-1")
        self.resubmit(pk=pending, expect=409)

    def test_only_the_submitting_driver_can_resubmit(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.resubmit(user=user, expect=403)
        self.resubmit(user=self.driver2.user, expect=404)

    def test_duplicate_bill_number_still_blocked_against_other_active_expenses(self):
        self.make_expense(self.issue_id, bill_number="OTHER-1")
        self.resubmit(data={"bill_number": "other-1"}, expect=400)


class AdminReadOnlyTests(MechBase):
    def setUp(self):
        super().setUp()
        self.eid = self.pending_at_manager()

    def test_admin_can_view_everything(self):
        self.api(self.admin, "get", "mechanical-expense-list", expect=200)
        self.api(self.admin, "get", "mechanical-expense-detail", pk=self.eid, expect=200)
        self.api(self.admin, "get", "mechanical-expense-history", pk=self.eid, expect=200)
        self.api(self.admin, "get", "mechanical-expense-summary", expect=200)
        attachment = self.expense(self.eid).attachments.first()
        self.api(self.admin, "get", "mechanical-expense-attachment-download", pk=self.eid, attachment_id=attachment.pk, expect=200)

    def test_admin_has_no_write_access_anywhere(self):
        issue = self.expense(self.eid).issue_id
        for name, data, kwargs in (
            ("mechanical-expense-verify", {}, {"pk": self.eid}),
            ("mechanical-expense-submit-to-manager", {}, {"pk": self.eid}),
            ("mechanical-expense-approve", {}, {"pk": self.eid}),
            ("mechanical-expense-reject", {"reason": "Admin must not reject"}, {"pk": self.eid}),
            ("mechanical-expense-resubmit", {}, {"pk": self.eid}),
            ("mechanical-expense-add-files", {"kind": "PHOTO", "files": [png()]}, {"pk": self.eid}),
            ("mechanical-issue-resolve", {"repair_details": "Admin resolving"}, {"pk": issue}),
        ):
            with self.subTest(endpoint=name):
                self.api(self.admin, "post", name, data, fmt="multipart", expect=403, **kwargs)
        self.api(self.admin, "post", "mechanical-expense-list", self.expense_payload(issue), fmt="multipart", expect=403)
        self.api(self.admin, "patch", "mechanical-issue-detail", {"severity": "MINOR"}, pk=issue, expect=403)
        expense = self.expense(self.eid)
        self.assertEqual((expense.status, expense.stage), ("PENDING", "SUBMITTED_TO_MANAGER"))

    def test_admin_still_cannot_decide_after_the_manager_approved(self):
        self.api(self.manager, "post", "mechanical-expense-approve", {}, pk=self.eid, expect=200)
        self.api(self.admin, "post", "mechanical-expense-reject", {"reason": "Overriding the manager"}, pk=self.eid, expect=403)
        self.assertEqual(self.expense(self.eid).status, "APPROVED")


class ListAndReportTests(MechBase):
    def setUp(self):
        super().setUp()
        self.issue_id = self.make_issue()
        self.pending = self.make_expense(self.issue_id, bill_number="L-1", amount="1000.00")
        self.at_manager = self.pending_at_manager(issue_id=self.issue_id, bill_number="L-2", amount="2000.00")
        self.approved = self.pending_at_manager(issue_id=self.issue_id, bill_number="L-3", amount="3000.00")
        self.api(self.manager, "post", "mechanical-expense-approve", {}, pk=self.approved, expect=200)
        self.rejected = self.pending_at_manager(issue_id=self.issue_id, bill_number="L-4", amount="500.00")
        self.api(self.manager, "post", "mechanical-expense-reject", {"reason": "Not a trip related repair"},
                 pk=self.rejected, expect=200)

    def ids(self, user, **params):
        resp = self.api(user, "get", "mechanical-expense-list", params, expect=200)
        return {r["id"] for r in resp.data["results"]}

    def test_scoping(self):
        everything = {self.pending, self.at_manager, self.approved, self.rejected}
        for user in (self.admin, self.manager, self.supervisor, self.driver.user):
            self.assertEqual(self.ids(user), everything)
        self.assertEqual(self.ids(self.supervisor2), set())
        self.assertEqual(self.ids(self.driver2.user), set())
        self.api(self.driver2.user, "get", "mechanical-expense-detail", pk=self.pending, expect=404)
        self.api(self.supervisor2, "get", "mechanical-expense-detail", pk=self.pending, expect=404)
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("mechanical-expense-list")).status_code, 401)

    def test_filters(self):
        self.assertEqual(self.ids(self.manager, status="APPROVED"), {self.approved})
        self.assertEqual(self.ids(self.manager, status="REJECTED"), {self.rejected})
        self.assertEqual(self.ids(self.manager, status="PENDING", stage="SUBMITTED_TO_MANAGER"), {self.at_manager})
        self.assertEqual(self.ids(self.manager, amount_min="2000", amount_max="3000"), {self.at_manager, self.approved})
        self.assertEqual(self.ids(self.manager, search="L-4"), {self.rejected})
        self.assertEqual(self.ids(self.manager, issue=self.issue_id), {self.pending, self.at_manager, self.approved, self.rejected})
        self.assertEqual(self.ids(self.manager, trip=self.trip.pk, driver=self.driver.pk).__len__(), 4)
        today = timezone.localdate().isoformat()
        self.assertEqual(len(self.ids(self.manager, date_from=today, date_to=today)), 4)
        self.assertEqual(self.ids(self.manager, date_from="2999-01-01"), set())

    def test_awaiting_my_action(self):
        self.assertEqual(self.ids(self.manager, awaiting_my_action="true"), {self.at_manager})
        self.assertEqual(self.ids(self.supervisor, awaiting_my_action="true"), {self.pending})
        self.assertEqual(self.ids(self.driver.user, awaiting_my_action="true"), {self.rejected})
        self.assertEqual(self.ids(self.admin, awaiting_my_action="true"), set())

    def test_summary_totals(self):
        resp = self.api(self.manager, "get", "mechanical-expense-summary", expect=200)
        self.assertEqual(resp.data["PENDING"], {"count": 2, "total": "3000.00"})
        self.assertEqual(resp.data["APPROVED"], {"count": 1, "total": "3000.00"})
        self.assertEqual(resp.data["REJECTED"], {"count": 1, "total": "500.00"})
        filtered = self.api(self.admin, "get", "mechanical-expense-summary", {"amount_min": "2500"}, expect=200)
        self.assertEqual(filtered.data["APPROVED"]["count"], 1)
        self.assertEqual(filtered.data["PENDING"]["count"], 0)
        nothing = self.api(self.driver2.user, "get", "mechanical-expense-summary", expect=200)
        self.assertEqual(nothing.data["APPROVED"], {"count": 0, "total": "0.00"})

    def test_completion_report_shows_expense_totals(self):
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": 1400}, expect=200)
        self.call(self.driver.user, "trip-complete", self.trip, {
            "summary": "Delivered all coils", "cargo_condition": "DELIVERED_OK", "receiver_name": "Ravi"}, expect=200)
        data = self.call(self.manager, "trip-completion-report", self.trip, method="get", expect=200).data
        self.assertEqual(data["mechanical_issues_count"], 1)
        self.assertEqual(data["mechanical_expenses"]["APPROVED"], {"count": 1, "total": "3000.00"})
        self.assertEqual(data["mechanical_expenses"]["PENDING"], {"count": 2, "total": "3000.00"})
        self.assertEqual(data["mechanical_expenses"]["REJECTED"], {"count": 1, "total": "500.00"})

    def test_attachment_download_is_authenticated_and_scoped(self):
        attachment = self.expense(self.pending).attachments.get()
        kwargs = {"pk": self.pending, "attachment_id": attachment.pk}
        for user in (self.admin, self.manager, self.supervisor, self.driver.user):
            resp = self.api(user, "get", "mechanical-expense-attachment-download", expect=200, **kwargs)
            self.assertEqual(resp["Content-Type"], "application/pdf")
            self.assertEqual(b"".join(resp.streaming_content), b"%PDF-1.4 repair bill")
        for user in (self.driver2.user, self.supervisor2):
            self.api(user, "get", "mechanical-expense-attachment-download", expect=404, **kwargs)
        self.api(self.manager, "get", "mechanical-expense-attachment-download", expect=404,
                 pk=self.at_manager, attachment_id=attachment.pk)
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("mechanical-expense-attachment-download", kwargs=kwargs)).status_code, 401)


class ReturnToDriverTests(MechBase):
    """Supervisor sends an undecided expense back to the Driver; Manager-only decisions are untouched."""

    def setUp(self):
        super().setUp()
        self.issue_id = self.make_issue()
        self.eid = self.make_expense(self.issue_id)

    def ret(self, user=None, data=None, pk=None, expect=200):
        return self.api(user or self.supervisor, "post", "mechanical-expense-return-to-driver",
                        {"reason": "Bill is blurry, please re-upload"} if data is None else data,
                        pk=pk or self.eid, expect=expect)

    def test_supervisor_returns_and_driver_is_notified_once(self):
        resp = self.ret()
        self.assertEqual(resp.data["status"], "RETURNED")
        self.assertEqual(resp.data["next_action_by"], "DRIVER")
        self.assertEqual(Notification.objects.filter(recipient=self.driver.user, event="EXPENSE_RETURNED").count(), 1)
        history = self.api(self.admin, "get", "mechanical-expense-history", pk=self.eid, expect=200).data
        self.assertEqual(history[-1]["action"], "RETURNED_TO_DRIVER")

    def test_reason_is_mandatory(self):
        self.ret(data={}, expect=400)
        self.ret(data={"reason": "no"}, expect=400)
        self.assertEqual(self.expense(self.eid).status, "PENDING")

    def test_only_assigned_supervisor_can_return(self):
        for user in (self.driver.user, self.manager, self.admin):
            self.ret(user=user, expect=403)
        self.assertEqual(self.expense(self.eid).status, "PENDING")

    def test_can_return_after_verification_but_not_after_submission_to_manager(self):
        self.verify_expense(self.eid)
        self.ret()
        other = self.make_expense(self.issue_id, bill_number="B-200")
        self.verify_expense(other)
        self.to_manager(other)
        self.ret(pk=other, expect=409)

    def test_returned_expense_cannot_be_decided_or_verified(self):
        self.ret()
        self.api(self.manager, "post", "mechanical-expense-approve", {}, pk=self.eid, expect=409)
        self.api(self.manager, "post", "mechanical-expense-reject", {"reason": "not valid"}, pk=self.eid, expect=409)
        self.verify_expense(self.eid, expect=409)
        self.ret(expect=409)

    def test_driver_resubmits_new_version_and_chain_restarts(self):
        self.ret()
        resp = self.api(self.driver.user, "post", "mechanical-expense-resubmit",
                        {"amount": "4200.00"}, pk=self.eid, fmt="multipart", expect=201)
        new_id = resp.data["id"]
        self.assertEqual((resp.data["version"], resp.data["status"], resp.data["stage"]),
                         (2, "PENDING", "DRIVER_SUBMITTED"))
        self.verify_expense(new_id)
        self.to_manager(new_id)
        self.api(self.manager, "post", "mechanical-expense-approve", {}, pk=new_id, expect=200)
        self.assertEqual(self.expense(self.eid).status, "RETURNED")  # old version stays on record

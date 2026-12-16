from django.core.files.uploadedfile import SimpleUploadedFile

from apps.mechanical.models import IssueAttachment, MechanicalIssue
from apps.notifications.models import Notification

from .helpers import MechBase, png


class ReportIssueTests(MechBase):
    def test_driver_reports_issue(self):
        resp = self.api(self.driver.user, "post", "mechanical-issue-list", self.issue_payload(
            odometer_km=1120, mechanic=self.mechanic.pk, mechanic_phone="+919876500111"), expect=201)
        self.assertEqual(resp.data["status"], "REPORTED")
        self.assertEqual(resp.data["category"], "TYRE")
        self.assertEqual(resp.data["severity"], "MAJOR")
        self.assertEqual(resp.data["trip_no"], self.trip.trip_no)
        self.assertEqual(resp.data["reported_by"], self.driver.user.pk)
        self.assertEqual(resp.data["mechanic_directory_name"], "Selvam Garage")
        self.assertEqual(resp.data["photos"], [])
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.current_odometer_km, 1120)

    def test_supervisor_and_creating_manager_notified(self):
        self.make_issue()
        for user in (self.supervisor, self.manager):
            note = Notification.objects.get(recipient=user, event="MECHANICAL_ISSUE_REPORTED")
            self.assertIn("tyre", note.body.lower())
            self.assertIn(self.trip.trip_no, note.body)
        self.assertFalse(Notification.objects.filter(recipient=self.admin, event="MECHANICAL_ISSUE_REPORTED").exists())

    def test_photos(self):
        resp = self.api(self.driver.user, "post", "mechanical-issue-list",
                        self.issue_payload(photos=[png("a.png"), png("b.png")]), fmt="multipart", expect=201)
        self.assertEqual(len(resp.data["photos"]), 2)
        self.assertEqual(IssueAttachment.objects.count(), 2)

    def test_photo_rules(self):
        pdf = SimpleUploadedFile("x.pdf", b"%PDF-1.4", content_type="application/pdf")
        resp = self.api(self.driver.user, "post", "mechanical-issue-list",
                        self.issue_payload(photos=[pdf]), fmt="multipart", expect=400)
        self.assertIn("photos", resp.data["error"]["details"])
        self.api(self.driver.user, "post", "mechanical-issue-list",
                 self.issue_payload(photos=[png(f"{i}.png") for i in range(6)]), fmt="multipart", expect=400)
        self.assertEqual(MechanicalIssue.objects.count(), 0)

    def test_validation(self):
        cases = {
            "description": self.issue_payload(description="bad"),
            "category": self.issue_payload(category="MAGIC"),
            "severity": self.issue_payload(severity="HUGE"),
            "mechanic_phone": self.issue_payload(mechanic_phone="abc"),
            "mechanic": self.issue_payload(mechanic=99999),
            "odometer_km": self.issue_payload(odometer_km=10),  # below the vehicle's reading
        }
        for field, data in cases.items():
            with self.subTest(field=field):
                resp = self.api(self.driver.user, "post", "mechanical-issue-list", data, expect=400)
                self.assertIn(field, resp.data["error"]["details"])
        self.api(self.driver.user, "post", "mechanical-issue-list", {}, expect=400)

    def test_inactive_directory_mechanic_rejected(self):
        self.mechanic.is_active = False
        self.mechanic.save()
        self.api(self.driver.user, "post", "mechanical-issue-list", self.issue_payload(mechanic=self.mechanic.pk), expect=400)

    def test_cannot_report_on_someone_elses_trip(self):
        resp = self.api(self.driver2.user, "post", "mechanical-issue-list", self.issue_payload(), expect=400)
        self.assertIn("trip", resp.data["error"]["details"])

    def test_trip_must_be_in_progress(self):
        approved = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        resp = self.api(self.driver2.user, "post", "mechanical-issue-list", self.issue_payload(trip=approved.pk), expect=409)
        self.assertEqual(resp.data["error"]["code"], "invalid_transition")

    def test_not_after_trip_completed(self):
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": 1300}, expect=200)
        self.call(self.driver.user, "trip-complete", self.trip, {
            "summary": "Delivered all coils", "cargo_condition": "DELIVERED_OK", "receiver_name": "Ravi"}, expect=200)
        self.api(self.driver.user, "post", "mechanical-issue-list", self.issue_payload(), expect=409)

    def test_only_drivers_report(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.api(user, "post", "mechanical-issue-list", self.issue_payload(), expect=403)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/v1/mechanical-issues/", self.issue_payload(), format="json").status_code, 401)


class UpdateIssueTests(MechBase):
    def setUp(self):
        super().setUp()
        self.issue_id = self.make_issue()

    def test_driver_records_repair_progress(self):
        resp = self.api(self.driver.user, "patch", "mechanical-issue-detail", {
            "status": "UNDER_REPAIR", "repair_details": "Spare fitted, welding rim", "mechanic_name": "Roadside Raju"},
            pk=self.issue_id, expect=200)
        self.assertEqual(resp.data["status"], "UNDER_REPAIR")
        self.assertEqual(resp.data["mechanic_name"], "Roadside Raju")

    def test_status_cannot_be_resolved_through_patch(self):
        resp = self.api(self.driver.user, "patch", "mechanical-issue-detail", {"status": "RESOLVED"},
                        pk=self.issue_id, expect=400)
        self.assertIn("status", resp.data["error"]["details"])

    def test_resolve(self):
        resp = self.api(self.driver.user, "post", "mechanical-issue-resolve",
                        {"repair_details": "Tyre replaced at Selvam Garage"}, pk=self.issue_id, expect=200)
        self.assertEqual(resp.data["status"], "RESOLVED")
        self.assertIsNotNone(resp.data["resolved_at"])
        self.assertEqual(resp.data["repair_details"], "Tyre replaced at Selvam Garage")

    def test_resolve_needs_repair_details(self):
        self.api(self.driver.user, "post", "mechanical-issue-resolve", {}, pk=self.issue_id, expect=400)
        self.api(self.driver.user, "post", "mechanical-issue-resolve", {"repair_details": "ok"}, pk=self.issue_id, expect=400)

    def test_resolved_issue_is_frozen(self):
        self.api(self.driver.user, "post", "mechanical-issue-resolve", {"repair_details": "Tyre replaced"}, pk=self.issue_id, expect=200)
        self.api(self.driver.user, "patch", "mechanical-issue-detail", {"severity": "MINOR"}, pk=self.issue_id, expect=409)
        self.api(self.driver.user, "post", "mechanical-issue-resolve", {"repair_details": "Again"}, pk=self.issue_id, expect=409)
        self.api(self.driver.user, "post", "mechanical-issue-photos", {"photos": [png()]}, fmt="multipart",
                 pk=self.issue_id, expect=409)

    def test_only_the_reporting_driver_can_change_it(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.api(user, "patch", "mechanical-issue-detail", {"severity": "MINOR"}, pk=self.issue_id, expect=403)
            self.api(user, "post", "mechanical-issue-resolve", {"repair_details": "Tyre replaced"}, pk=self.issue_id, expect=403)
        self.api(self.driver2.user, "patch", "mechanical-issue-detail", {"severity": "MINOR"}, pk=self.issue_id, expect=404)
        self.api(self.driver2.user, "post", "mechanical-issue-resolve", {"repair_details": "Tyre replaced"}, pk=self.issue_id, expect=404)

    def test_add_photos_later(self):
        resp = self.api(self.driver.user, "post", "mechanical-issue-photos", {"photos": [png()]}, fmt="multipart",
                        pk=self.issue_id, expect=200)
        self.assertEqual(len(resp.data["photos"]), 1)
        self.api(self.driver.user, "post", "mechanical-issue-photos", {}, fmt="multipart", pk=self.issue_id, expect=400)

    def test_update_validation(self):
        self.api(self.driver.user, "patch", "mechanical-issue-detail", {"description": "no"}, pk=self.issue_id, expect=400)
        self.api(self.driver.user, "patch", "mechanical-issue-detail", {"severity": "HUGE"}, pk=self.issue_id, expect=400)
        self.api(self.driver.user, "put", "mechanical-issue-detail", {}, pk=self.issue_id, expect=405)


class ViewIssuesTests(MechBase):
    def setUp(self):
        super().setUp()
        self.first = self.make_issue(category="TYRE", severity="MINOR")
        self.photo_issue = self.api(self.driver.user, "post", "mechanical-issue-list", self.issue_payload(
            category="ENGINE", severity="CRITICAL", description="Engine overheating badly", photos=[png()]),
            fmt="multipart", expect=201).data["id"]

    def count(self, user, **params):
        resp = self.api(user, "get", "mechanical-issue-list", params, expect=200)
        return resp.data["count"]

    def test_who_sees_what(self):
        for user in (self.admin, self.manager, self.manager2, self.supervisor, self.driver.user):
            self.assertEqual(self.count(user), 2, user)
        self.assertEqual(self.count(self.supervisor2), 0)
        self.assertEqual(self.count(self.driver2.user), 0)
        self.api(self.supervisor2, "get", "mechanical-issue-detail", pk=self.first, expect=404)
        self.api(self.driver2.user, "get", "mechanical-issue-detail", pk=self.first, expect=404)
        self.api(self.admin, "get", "mechanical-issue-detail", pk=self.first, expect=200)

    def test_filters_and_search(self):
        self.assertEqual(self.count(self.manager, category="ENGINE"), 1)
        self.assertEqual(self.count(self.manager, severity="MINOR"), 1)
        self.assertEqual(self.count(self.manager, status="RESOLVED"), 0)
        self.assertEqual(self.count(self.manager, trip=self.trip.pk), 2)
        self.assertEqual(self.count(self.manager, driver=self.driver.pk), 2)
        self.assertEqual(self.count(self.manager, search="overheating"), 1)

    def test_photo_download_is_authenticated_and_scoped(self):
        photo = IssueAttachment.objects.get()
        kwargs = {"pk": self.photo_issue, "photo_id": photo.pk}
        for user in (self.admin, self.manager, self.supervisor, self.driver.user):
            resp = self.api(user, "get", "mechanical-issue-photo-download", expect=200, **kwargs)
            self.assertEqual(resp["Content-Type"], "image/png")
        self.api(self.driver2.user, "get", "mechanical-issue-photo-download", expect=404, **kwargs)
        self.api(self.supervisor2, "get", "mechanical-issue-photo-download", expect=404, **kwargs)
        self.api(self.admin, "get", "mechanical-issue-photo-download", expect=404, pk=self.first, photo_id=photo.pk)
        self.client.credentials()
        from django.urls import reverse

        self.assertEqual(self.client.get(reverse("mechanical-issue-photo-download", kwargs=kwargs)).status_code, 401)

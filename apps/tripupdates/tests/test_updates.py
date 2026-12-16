from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from apps.notifications.models import Notification
from apps.trips.tests.helpers import TripBase
from apps.tripupdates.models import TripUpdate, TripUpdateAttachment


def png(name="p.png"):
    return SimpleUploadedFile(name, b"\x89PNG\r\n\x1a\n fake image bytes", content_type="image/png")


class UpdateBase(TripBase):
    def setUp(self):
        super().setUp()
        self.trip = self.started(km=1000)

    def post(self, user, data, trip=None, fmt="json", expect=None):
        self.auth(user)
        resp = self.client.post(reverse("trip-update-list", args=[(trip or self.trip).pk]), data, format=fmt)
        if expect is not None:
            self.assertEqual(resp.status_code, expect, getattr(resp, "data", resp))
        return resp

    def driver_post(self, data, **kw):
        return self.post(self.driver.user, data, **kw)


class CreateUpdateTests(UpdateBase):
    def test_driver_posts_progress_update(self):
        resp = self.driver_post(
            {"update_type": "PROGRESS", "location_text": "Krishnagiri toll", "progress_percent": 40,
             "odometer_km": 1150, "notes": "Smooth run"}, expect=201)
        self.assertEqual(resp.data["update_type"], "PROGRESS")
        self.assertEqual(resp.data["location_text"], "Krishnagiri toll")
        self.assertEqual(resp.data["created_by"], self.driver.user.pk)
        self.assertEqual(resp.data["trip_no"], self.trip.trip_no)
        self.assertEqual(resp.data["attachments"], [])
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.current_odometer_km, 1150)

    def test_supervisor_and_creating_manager_are_notified(self):
        self.driver_post({"update_type": "LOCATION", "location_text": "Hosur"}, expect=201)
        for user in (self.supervisor, self.manager):
            note = Notification.objects.get(recipient=user, event="TRIP_UPDATED")
            self.assertIn("Hosur", note.body)
            self.assertIn(self.trip.trip_no, note.body)
        self.assertFalse(Notification.objects.filter(recipient=self.admin, event="TRIP_UPDATED").exists())

    def test_every_update_type_is_accepted(self):
        for kind in ("PROGRESS", "LOCATION", "DELAY", "LOADING", "UNLOADING", "REST_STOP", "OTHER"):
            with self.subTest(kind=kind):
                self.driver_post({"update_type": kind, "location_text": "Somewhere", "notes": "n"}, expect=201)

    def test_photos_via_multipart(self):
        resp = self.driver_post(
            {"update_type": "OTHER", "notes": "Cargo secured", "photos": [png("a.png"), png("b.png")]},
            fmt="multipart", expect=201)
        self.assertEqual(len(resp.data["attachments"]), 2)
        self.assertEqual(TripUpdateAttachment.objects.count(), 2)
        self.assertEqual(resp.data["attachments"][0]["original_filename"], "a.png")
        self.assertIn("/attachments/", resp.data["attachments"][0]["download_url"])

    def test_photo_only_update(self):
        self.driver_post({"update_type": "OTHER", "photos": [png()]}, fmt="multipart", expect=201)

    def test_photo_rules(self):
        too_many = [png(f"{i}.png") for i in range(6)]
        resp = self.driver_post({"update_type": "OTHER", "photos": too_many}, fmt="multipart", expect=400)
        self.assertIn("photos", resp.data["error"]["details"])
        pdf = SimpleUploadedFile("bill.pdf", b"%PDF-1.4", content_type="application/pdf")
        resp = self.driver_post({"update_type": "OTHER", "photos": [pdf]}, fmt="multipart", expect=400)
        self.assertIn("photos", resp.data["error"]["details"])
        exe = SimpleUploadedFile("x.exe", b"MZ")
        self.driver_post({"update_type": "OTHER", "photos": [exe]}, fmt="multipart", expect=400)
        self.assertEqual(TripUpdate.objects.count(), 0)

    @override_settings(MAX_UPLOAD_SIZE_MB=1)
    def test_oversize_photo_rejected(self):
        big = SimpleUploadedFile("big.png", b"x" * (1024 * 1024 + 1), content_type="image/png")
        self.driver_post({"update_type": "OTHER", "photos": [big]}, fmt="multipart", expect=400)

    def test_validation_rules(self):
        cases = {
            "update_type": {"update_type": "TELEPORT", "notes": "x"},
            "location_text": {"update_type": "LOCATION"},
            "notes": {"update_type": "DELAY"},
            "progress_percent": {"update_type": "PROGRESS", "progress_percent": 101},
        }
        for field, data in cases.items():
            with self.subTest(field=field):
                resp = self.driver_post(data, expect=400)
                self.assertIn(field, resp.data["error"]["details"])
        self.driver_post({"update_type": "PROGRESS"}, expect=400)
        self.driver_post({"update_type": "OTHER"}, expect=400)
        self.driver_post({}, expect=400)
        self.driver_post({"update_type": "LOCATION", "location_text": "   "}, expect=400)

    def test_progress_cannot_go_backwards(self):
        self.driver_post({"update_type": "PROGRESS", "progress_percent": 60}, expect=201)
        resp = self.driver_post({"update_type": "PROGRESS", "progress_percent": 50}, expect=400)
        self.assertIn("progress_percent", resp.data["error"]["details"])
        self.driver_post({"update_type": "PROGRESS", "progress_percent": 60}, expect=201)
        self.driver_post({"update_type": "PROGRESS", "progress_percent": 80}, expect=201)

    def test_odometer_cannot_go_backwards(self):
        self.driver_post({"update_type": "PROGRESS", "odometer_km": 1200, "notes": "Crossed Salem"}, expect=201)
        resp = self.driver_post({"update_type": "PROGRESS", "odometer_km": 1100, "notes": "Odometer typo"}, expect=400)
        self.assertIn("odometer_km", resp.data["error"]["details"])

    def test_only_the_assigned_driver_can_post(self):
        for user in (self.supervisor, self.manager, self.admin):
            self.post(user, {"update_type": "LOCATION", "location_text": "X"}, expect=403)
        self.post(self.driver2.user, {"update_type": "LOCATION", "location_text": "X"}, expect=404)
        self.client.credentials()
        resp = self.client.post(reverse("trip-update-list", args=[self.trip.pk]),
                                {"update_type": "LOCATION", "location_text": "X"}, format="json")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(TripUpdate.objects.count(), 0)

    def test_updates_only_while_in_progress(self):
        before = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk)
        resp = self.post(self.driver2.user, {"update_type": "LOCATION", "location_text": "X"}, trip=before, expect=409)
        self.assertEqual(resp.data["error"]["code"], "invalid_transition")
        self.call(self.driver.user, "trip-end", self.trip, {"end_odometer_km": 1300}, expect=200)
        self.driver_post({"update_type": "LOCATION", "location_text": "Destination"}, expect=201)  # still in progress
        self.call(self.driver.user, "trip-complete", self.trip, self_complete_payload(), expect=200)
        self.driver_post({"update_type": "LOCATION", "location_text": "Late"}, expect=409)


def self_complete_payload(**over):
    data = {"summary": "Delivered all coils", "cargo_condition": "DELIVERED_OK", "receiver_name": "Ravi"}
    data.update(over)
    return data


class ViewUpdatesTests(UpdateBase):
    def setUp(self):
        super().setUp()
        self.first = self.driver_post({"update_type": "LOCATION", "location_text": "Hosur"}, expect=201).data["id"]
        self.second = self.driver_post(
            {"update_type": "PROGRESS", "progress_percent": 30, "photos": [png()]}, fmt="multipart", expect=201
        ).data["id"]

    def listing(self, user, trip=None, expect=200, **params):
        self.auth(user)
        resp = self.client.get(reverse("trip-update-list", args=[(trip or self.trip).pk]), params)
        self.assertEqual(resp.status_code, expect, getattr(resp, "data", resp))
        return resp

    def test_admin_manager_assigned_supervisor_and_driver_can_view(self):
        for user in (self.admin, self.manager, self.manager2, self.supervisor, self.driver.user):
            resp = self.listing(user)
            self.assertEqual(resp.data["count"], 2, user)
            self.assertEqual([r["id"] for r in resp.data["results"]], [self.second, self.first])  # newest first

    def test_other_supervisor_and_driver_cannot_view(self):
        self.listing(self.supervisor2, expect=404)
        self.listing(self.driver2.user, expect=404)

    def test_filter_by_type_and_date(self):
        self.assertEqual(self.listing(self.manager, update_type="LOCATION").data["count"], 1)
        self.assertEqual(self.listing(self.manager, date_from="2999-01-01").data["count"], 0)

    def test_detail(self):
        self.auth(self.supervisor)
        resp = self.client.get(reverse("trip-update-detail", args=[self.trip.pk, self.second]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["attachments"]), 1)
        self.auth(self.supervisor2)
        self.assertEqual(self.client.get(reverse("trip-update-detail", args=[self.trip.pk, self.second])).status_code, 404)

    def test_photo_download_is_authenticated_and_scoped(self):
        attachment = TripUpdateAttachment.objects.get()
        url = reverse("trip-update-attachment-download", args=[self.trip.pk, self.second, attachment.pk])
        self.auth(self.manager)
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "image/png")
        self.assertTrue(b"".join(resp.streaming_content).startswith(b"\x89PNG"))
        for user in (self.driver.user, self.supervisor, self.admin):
            self.auth(user)
            self.assertEqual(self.client.get(url).status_code, 200)
        for user in (self.driver2.user, self.supervisor2):
            self.auth(user)
            self.assertEqual(self.client.get(url).status_code, 404)
        self.client.credentials()
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_download_url_must_match_the_update(self):
        attachment = TripUpdateAttachment.objects.get()
        wrong = reverse("trip-update-attachment-download", args=[self.trip.pk, self.first, attachment.pk])
        self.auth(self.manager)
        self.assertEqual(self.client.get(wrong).status_code, 404)

    def test_global_feed_is_scoped(self):
        other = self.admin_approved(driver=self.driver2, vehicle=self.vehicle2.pk, supervisor=self.supervisor2)
        other = self.started(other, km=50)
        self.post(self.driver2.user, {"update_type": "LOCATION", "location_text": "Salem"}, trip=other, expect=201)
        url = reverse("trip-update-all")

        def count(user, **params):
            self.auth(user)
            resp = self.client.get(url, params)
            self.assertEqual(resp.status_code, 200)
            return resp.data["count"]

        self.assertEqual(count(self.admin), 3)
        self.assertEqual(count(self.manager), 3)
        self.assertEqual(count(self.supervisor), 2)   # sup is on the first trip only
        self.assertEqual(count(self.driver.user), 2)
        self.assertEqual(count(self.driver2.user), 1)
        self.assertEqual(count(self.manager, trip=other.pk), 1)
        self.assertEqual(count(self.manager, driver=self.driver2.pk), 1)
        self.assertEqual(count(self.manager, search="Salem"), 1)

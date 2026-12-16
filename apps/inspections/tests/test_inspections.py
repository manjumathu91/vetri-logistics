import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_user, make_vehicle

MEDIA = tempfile.mkdtemp(prefix="vetri_insp_")


@override_settings(MEDIA_ROOT=MEDIA)
class InspectionTests(AuthMixin, APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.sup = make_user(Role.SUPERVISOR, "sup")
        self.driver = make_user(Role.DRIVER, "drv")
        self.vehicle = make_vehicle("TN01AA0001")

    def body(self, **over):
        data = {"vehicle": self.vehicle.pk, "inspected_on": "2026-12-01", "engine": "GOOD", "tyres": "FAIR", "brakes": "GOOD",
                "lights": "GOOD", "general": "GOOD", "status": "PASSED"}
        data.update(over)
        return data

    def test_supervisor_creates_with_photo_and_lists(self):
        self.auth(self.sup)
        photo = SimpleUploadedFile("i.png", b"\x89PNG\r\n\x1a\n" + b"0" * 10, content_type="image/png")
        resp = self.client.post(reverse("inspection-list"), {**self.body(), "photos": [photo]}, format="multipart")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["vehicle_registration"], "TN01AA0001")
        self.assertEqual(len(resp.data["photos"]), 1)
        self.assertEqual(self.client.get(reverse("inspection-list"), {"status": "PASSED"}).data["count"], 1)
        url = resp.data["photos"][0]["download_url"]
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_failed_inspection_needs_remarks(self):
        self.auth(self.sup)
        resp = self.client.post(reverse("inspection-list"), self.body(status="FAILED"), format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.client.post(reverse("inspection-list"), self.body(status="FAILED", remarks="Brakes worn"), format="json").status_code, 201)

    def test_driver_has_no_access_and_future_date_rejected(self):
        self.auth(self.driver)
        self.assertEqual(self.client.get(reverse("inspection-list")).status_code, 403)
        self.assertEqual(self.client.post(reverse("inspection-list"), self.body(), format="json").status_code, 403)
        self.auth(self.sup)
        self.assertEqual(self.client.post(reverse("inspection-list"), self.body(inspected_on="2999-01-01"), format="json").status_code, 400)

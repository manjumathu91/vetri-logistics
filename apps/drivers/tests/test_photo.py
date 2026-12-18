import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user

TMP = tempfile.mkdtemp()
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def png(name="me.png", data=PNG):
    return SimpleUploadedFile(name, data, content_type="image/png")


@override_settings(MEDIA_ROOT=TMP)
class DriverPhotoTests(AuthMixin, APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.d1, self.d2 = make_driver("P1"), make_driver("P2")
        self.admin = make_user(Role.ADMIN, "adm")
        self.manager = make_user(Role.MANAGER, "mgr")
        self.sup = make_user(Role.SUPERVISOR, "sup")

    def url(self, d):
        return reverse("driver-photo", args=[d.pk])

    def upload(self, user, d, f=None, expect=None):
        self.auth(user)
        resp = self.client.post(self.url(d), {"photo": f or png()}, format="multipart")
        if expect:
            self.assertEqual(resp.status_code, expect, getattr(resp, "data", resp))
        return resp

    def test_admin_manager_and_driver_self_can_upload(self):
        for user, d in ((self.admin, self.d1), (self.manager, self.d1), (self.d2.user, self.d2)):
            data = self.upload(user, d, expect=200).data
            self.assertTrue(data["has_photo"])
            self.assertEqual(data["photo_url"], f"/api/v1/drivers/{d.pk}/photo/")

    def test_supervisor_and_other_driver_cannot_upload(self):
        self.upload(self.sup, self.d1, expect=403)
        self.upload(self.d2.user, self.d1, expect=404)  # not even visible
        self.d1.refresh_from_db()
        self.assertFalse(self.d1.photo)

    def test_validation_extension_content_and_size(self):
        bad = {
            "exe": SimpleUploadedFile("x.exe", b"MZ" + b"0" * 20),
            "pdf": SimpleUploadedFile("x.pdf", b"%PDF-1.4 x"),
            "fake png": SimpleUploadedFile("x.png", b"not really an image"),
            "huge": SimpleUploadedFile("x.png", PNG + b"0" * (6 * 1024 * 1024)),
        }
        for label, f in bad.items():
            with self.subTest(label):
                resp = self.upload(self.admin, self.d1, f)
                self.assertEqual(resp.status_code, 400, label)
                self.assertIn("photo", resp.data["error"]["details"])
        self.d1.refresh_from_db()
        self.assertFalse(self.d1.photo)

    def test_download_access_and_headers(self):
        self.upload(self.admin, self.d1, expect=200)
        for user in (self.admin, self.manager, self.sup, self.d1.user):
            self.auth(user)
            resp = self.client.get(self.url(self.d1))
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp["X-Content-Type-Options"], "nosniff")
            self.assertEqual(b"".join(resp.streaming_content), PNG)
        self.auth(self.d2.user)
        self.assertEqual(self.client.get(self.url(self.d1)).status_code, 404)
        self.client.credentials()
        self.assertEqual(self.client.get(self.url(self.d1)).status_code, 401)

    def test_no_photo_is_404_and_replace_and_delete(self):
        self.auth(self.admin)
        self.assertEqual(self.client.get(self.url(self.d1)).status_code, 404)
        self.upload(self.admin, self.d1, expect=200)
        self.d1.refresh_from_db()
        first = self.d1.photo.name
        self.upload(self.admin, self.d1, png("b.png"), expect=200)
        self.d1.refresh_from_db()
        self.assertNotEqual(first, self.d1.photo.name)
        self.assertFalse(self.d1.photo.storage.exists(first))
        self.auth(self.admin)
        self.assertEqual(self.client.delete(self.url(self.d1)).data["has_photo"], False)
        self.auth(self.sup)
        self.assertEqual(self.client.delete(self.url(self.d1)).status_code, 403)

    def test_internal_path_not_exposed_in_profile(self):
        self.upload(self.admin, self.d1, expect=200)
        self.auth(self.admin)
        data = self.client.get(reverse("driver-detail", args=[self.d1.pk])).data
        self.assertNotIn("photo", data)
        self.assertNotIn("media", str(data))

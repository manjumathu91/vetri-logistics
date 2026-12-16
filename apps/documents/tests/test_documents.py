import shutil
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user, make_vehicle
from apps.documents import services
from apps.documents.models import Document

TEMP_MEDIA = tempfile.mkdtemp(prefix="vetri_test_media_")
PDF = b"%PDF-1.4 sample document"


def pdf(name="doc.pdf", content=PDF):
    return SimpleUploadedFile(name, content, content_type="application/pdf")


def make_document(owner_kind="driver", owner=None, uploader=None, **over):
    fields = {"document_type": "LICENSE" if owner_kind == "driver" else "RC"}
    fields[owner_kind] = owner
    fields.update(over)
    return services.create_document(uploaded_by=uploader, file=pdf(), **fields)


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class DocumentBase(AuthMixin, APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.driver = make_driver("DOC1")
        self.other_driver = make_driver("DOC2")
        self.vehicle = make_vehicle("TN20DD0001")
        self.manager = make_user(Role.MANAGER, "mgr")
        self.supervisor = make_user(Role.SUPERVISOR, "sup")
        self.admin = make_user(Role.ADMIN, "adm")


class DocumentCreateTests(DocumentBase):
    def post(self, **over):
        data = {"driver": self.driver.pk, "document_type": "LICENSE", "document_number": "DL123",
                "expiry_date": str(timezone.localdate() + timedelta(days=100)), "file": pdf()}
        data.update(over)
        data = {k: v for k, v in data.items() if v is not None}
        return self.client.post(reverse("document-list"), data, format="multipart")

    def test_manager_uploads_driver_document(self):
        self.auth(self.manager)
        resp = self.post()
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["owner_type"], "DRIVER")
        self.assertFalse(resp.data["is_verified"])
        self.assertIn("/documents/", resp.data["download_url"])
        self.assertNotIn("file", resp.data)
        doc = Document.objects.get(pk=resp.data["id"])
        self.assertEqual(doc.original_filename, "doc.pdf")
        self.assertEqual(doc.uploaded_by, self.manager)
        self.assertTrue(doc.file.name.endswith(".pdf"))
        self.assertNotIn("doc.pdf", doc.file.name)  # stored under a random name

    def test_admin_uploads_vehicle_document(self):
        self.auth(self.admin)
        resp = self.post(driver=None, vehicle=self.vehicle.pk, document_type="INSURANCE")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["owner_type"], "VEHICLE")
        self.assertEqual(resp.data["vehicle_registration"], "TN20DD0001")

    def test_exactly_one_owner_required(self):
        self.auth(self.manager)
        self.assertEqual(self.post(driver=None).status_code, 400)
        self.assertEqual(self.post(vehicle=self.vehicle.pk).status_code, 400)

    def test_document_type_must_match_owner(self):
        self.auth(self.manager)
        resp = self.post(document_type="RC")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("document_type", resp.data["error"]["details"])
        resp = self.post(driver=None, vehicle=self.vehicle.pk, document_type="LICENSE")
        self.assertEqual(resp.status_code, 400)

    def test_expiry_before_issue_rejected(self):
        self.auth(self.manager)
        resp = self.post(issue_date="2026-06-01", expiry_date="2026-01-01")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("expiry_date", resp.data["error"]["details"])

    def test_file_required(self):
        self.auth(self.manager)
        resp = self.post(file=None)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("file", resp.data["error"]["details"])

    def test_bad_extension_rejected(self):
        self.auth(self.manager)
        resp = self.post(file=SimpleUploadedFile("virus.exe", b"MZ", content_type="application/octet-stream"))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("file", resp.data["error"]["details"])
        self.assertEqual(Document.objects.count(), 0)

    @override_settings(MAX_UPLOAD_SIZE_MB=1)
    def test_oversize_rejected(self):
        self.auth(self.manager)
        resp = self.post(file=pdf("big.pdf", b"x" * (1024 * 1024 + 1)))
        self.assertEqual(resp.status_code, 400)

    def test_images_are_accepted(self):
        self.auth(self.manager)
        resp = self.post(document_type="PHOTO",
                         file=SimpleUploadedFile("me.png", b"\x89PNG\r\n", content_type="image/png"))
        self.assertEqual(resp.status_code, 201, resp.data)

    def test_supervisor_and_driver_cannot_upload(self):
        for user in (self.supervisor, self.driver.user):
            self.auth(user)
            self.assertEqual(self.post().status_code, 403)

    def test_anonymous_denied(self):
        self.assertEqual(self.client.get(reverse("document-list")).status_code, 401)

    def test_database_constraint_enforces_single_owner(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.create(document_type="OTHER", file="documents/x.pdf")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Document.objects.create(
                document_type="OTHER", file="documents/x.pdf", driver=self.driver, vehicle=self.vehicle
            )


class DocumentAccessTests(DocumentBase):
    def setUp(self):
        super().setUp()
        self.mine = make_document("driver", self.driver)
        self.theirs = make_document("driver", self.other_driver)
        self.vdoc = make_document("vehicle", self.vehicle)

    def test_staff_see_everything(self):
        for user in (self.admin, self.manager, self.supervisor):
            self.auth(user)
            self.assertEqual(self.client.get(reverse("document-list")).data["count"], 3)

    def test_driver_sees_only_own_documents(self):
        self.auth(self.driver.user)
        resp = self.client.get(reverse("document-list"))
        self.assertEqual({r["id"] for r in resp.data["results"]}, {self.mine.pk})
        self.assertEqual(self.client.get(reverse("document-detail", args=[self.theirs.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("document-detail", args=[self.vdoc.pk])).status_code, 404)

    def test_download_returns_file(self):
        self.auth(self.supervisor)
        resp = self.client.get(reverse("document-download", args=[self.mine.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(b"".join(resp.streaming_content), PDF)
        self.assertEqual(resp["Content-Type"], "application/pdf")

    def test_driver_download_rules(self):
        self.auth(self.driver.user)
        self.assertEqual(self.client.get(reverse("document-download", args=[self.mine.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("document-download", args=[self.theirs.pk])).status_code, 404)

    def test_download_requires_login(self):
        self.assertEqual(self.client.get(reverse("document-download", args=[self.mine.pk])).status_code, 401)

    def test_driver_cannot_edit_or_delete(self):
        self.auth(self.driver.user)
        url = reverse("document-detail", args=[self.mine.pk])
        self.assertEqual(self.client.patch(url, {"notes": "x"}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)


class DocumentVerifyTests(DocumentBase):
    def setUp(self):
        super().setUp()
        self.doc = make_document("driver", self.driver, document_number="A1")
        self.url = reverse("document-verify", args=[self.doc.pk])

    def test_staff_roles_can_verify(self):
        for user in (self.supervisor, self.manager, self.admin):
            with self.subTest(user=user.username):
                Document.objects.filter(pk=self.doc.pk).update(is_verified=False)
                self.auth(user)
                resp = self.client.post(self.url, {"remarks": "Checked original"}, format="json")
                self.assertEqual(resp.status_code, 200, resp.data)
                self.assertTrue(resp.data["is_verified"])
                self.assertEqual(resp.data["verified_by"], user.pk)
                self.assertEqual(resp.data["verification_remarks"], "Checked original")

    def test_driver_cannot_verify(self):
        self.auth(self.driver.user)
        self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 403)
        self.doc.refresh_from_db()
        self.assertFalse(self.doc.is_verified)

    def test_editing_details_resets_verification(self):
        self.auth(self.manager)
        self.client.post(self.url, {}, format="json")
        resp = self.client.patch(
            reverse("document-detail", args=[self.doc.pk]), {"document_number": "CHANGED"}, format="json"
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["is_verified"])
        self.assertIsNone(resp.data["verified_by"])

    def test_editing_notes_keeps_verification(self):
        self.auth(self.manager)
        self.client.post(self.url, {}, format="json")
        resp = self.client.patch(reverse("document-detail", args=[self.doc.pk]), {"notes": "fine"}, format="json")
        self.assertTrue(resp.data["is_verified"])

    def test_replacing_file_resets_verification_and_removes_old_file(self):
        self.auth(self.manager)
        self.client.post(self.url, {}, format="json")
        old_name = Document.objects.get(pk=self.doc.pk).file.name
        resp = self.client.patch(
            reverse("document-detail", args=[self.doc.pk]),
            {"file": pdf("new.pdf", b"%PDF-new")}, format="multipart",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["is_verified"])
        doc = Document.objects.get(pk=self.doc.pk)
        self.assertNotEqual(doc.file.name, old_name)
        self.assertEqual(doc.original_filename, "new.pdf")
        self.assertFalse(doc.file.storage.exists(old_name))

    def test_owner_cannot_be_changed(self):
        self.auth(self.manager)
        self.client.patch(
            reverse("document-detail", args=[self.doc.pk]), {"driver": self.other_driver.pk}, format="json"
        )
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.driver_id, self.driver.pk)

    def test_update_type_must_fit_owner(self):
        self.auth(self.manager)
        resp = self.client.patch(reverse("document-detail", args=[self.doc.pk]), {"document_type": "RC"}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_delete_removes_record_and_file(self):
        self.auth(self.admin)
        doc = Document.objects.get(pk=self.doc.pk)
        path, storage = doc.file.name, doc.file.storage
        self.assertTrue(storage.exists(path))
        self.assertEqual(self.client.delete(reverse("document-detail", args=[doc.pk])).status_code, 204)
        self.assertFalse(Document.objects.filter(pk=doc.pk).exists())
        self.assertFalse(storage.exists(path))


class DocumentExpiryTests(DocumentBase):
    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        self.expired = make_document("driver", self.driver, expiry_date=today - timedelta(days=3))
        self.soon = make_document("vehicle", self.vehicle, expiry_date=today + timedelta(days=12))
        self.far = make_document("driver", self.other_driver, expiry_date=today + timedelta(days=300))
        self.noexpiry = make_document("driver", self.other_driver, document_type="AADHAAR")

    def ids(self, url, **params):
        resp = self.client.get(url, params)
        self.assertEqual(resp.status_code, 200, resp.data)
        return [r["id"] for r in resp.data["results"]]

    def test_expiring_endpoint_lists_expired_and_soon_in_order(self):
        self.auth(self.manager)
        ids = self.ids(reverse("document-expiring"), days=30)
        self.assertEqual(ids, [self.expired.pk, self.soon.pk])

    def test_expiring_default_window_and_bad_days(self):
        self.auth(self.supervisor)
        self.assertEqual(self.ids(reverse("document-expiring")), [self.expired.pk, self.soon.pk])
        self.assertEqual(self.ids(reverse("document-expiring"), days="abc"), [self.expired.pk, self.soon.pk])

    def test_expiring_is_staff_only(self):
        self.auth(self.driver.user)
        self.assertEqual(self.client.get(reverse("document-expiring")).status_code, 403)

    def test_filters(self):
        self.auth(self.manager)
        url = reverse("document-list")
        self.assertEqual(self.ids(url, expired="true"), [self.expired.pk])
        self.assertEqual(self.ids(url, expiring_in=30), [self.soon.pk])
        self.assertEqual(set(self.ids(url, owner_type="VEHICLE")), {self.soon.pk})
        self.assertEqual(set(self.ids(url, document_type="AADHAAR")), {self.noexpiry.pk})
        self.assertEqual(set(self.ids(url, driver=self.other_driver.pk)), {self.far.pk, self.noexpiry.pk})
        self.assertEqual(set(self.ids(url, is_verified="false")),
                         {self.expired.pk, self.soon.pk, self.far.pk, self.noexpiry.pk})

    def test_expiry_flags(self):
        self.auth(self.manager)
        resp = self.client.get(reverse("document-detail", args=[self.expired.pk]))
        self.assertTrue(resp.data["is_expired"])
        self.assertEqual(resp.data["days_to_expiry"], -3)
        resp = self.client.get(reverse("document-detail", args=[self.noexpiry.pk]))
        self.assertFalse(resp.data["is_expired"])
        self.assertIsNone(resp.data["days_to_expiry"])

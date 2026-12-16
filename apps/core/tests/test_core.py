from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.permissions import IsAdmin, IsAdminOrManager, IsDriver, IsStaffRole
from apps.core.testing import make_user
from apps.core.validators import validate_upload


class HealthAndSchemaTests(APITestCase):
    def test_health_is_public(self):
        resp = self.client.get(reverse("health"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, {"status": "ok", "database": "ok"})

    def test_openapi_schema_generates(self):
        resp = self.client.get(reverse("schema"))
        self.assertEqual(resp.status_code, 200)


class _Req:
    def __init__(self, user):
        self.user = user


class RolePermissionTests(TestCase):
    def check(self, perm_cls, user):
        return perm_cls().has_permission(_Req(user), None)

    def test_each_role_permission(self):
        admin = make_user(Role.ADMIN)
        manager = make_user(Role.MANAGER)
        supervisor = make_user(Role.SUPERVISOR)
        driver = make_user(Role.DRIVER)
        self.assertTrue(self.check(IsAdmin, admin))
        self.assertFalse(self.check(IsAdmin, manager))
        self.assertTrue(self.check(IsAdminOrManager, manager))
        self.assertFalse(self.check(IsAdminOrManager, supervisor))
        self.assertTrue(self.check(IsDriver, driver))
        self.assertFalse(self.check(IsStaffRole, driver))
        self.assertTrue(self.check(IsStaffRole, supervisor))

    def test_inactive_user_denied(self):
        admin = make_user(Role.ADMIN)
        admin.is_active = False
        self.assertFalse(self.check(IsAdmin, admin))


class UploadValidatorTests(TestCase):
    def test_accepts_allowed_extension(self):
        validate_upload(SimpleUploadedFile("bill.pdf", b"%PDF-1.4 x"))

    def test_rejects_bad_extension(self):
        with self.assertRaises(DjangoValidationError):
            validate_upload(SimpleUploadedFile("run.exe", b"x"))

    @override_settings(MAX_UPLOAD_SIZE_MB=1)
    def test_rejects_large_file(self):
        with self.assertRaises(DjangoValidationError):
            validate_upload(SimpleUploadedFile("big.png", b"x" * (1024 * 1024 + 1)))

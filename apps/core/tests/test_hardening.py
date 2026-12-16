import logging
from io import StringIO

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user
from apps.core.validators import validate_upload
from apps.drivers.models import DriverProfile
from apps.mechanics.models import Mechanic
from apps.vehicles.models import Vehicle


class ThrottleTestBase(AuthMixin, APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)


class LoginThrottleTests(ThrottleTestBase):
    @override_settings(LOGIN_THROTTLE_RATE="3/min")
    def test_password_guessing_is_slowed_down(self):
        user = make_user(Role.MANAGER, "mgr")
        for _ in range(3):
            self.assertEqual(self.login(user, password="wrong-password").status_code, 401)
        resp = self.login(user, password="wrong-password")
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["error"]["code"], "throttled")
        # even the correct password is refused while the limit is active
        self.assertEqual(self.login(user).status_code, 429)

    def test_no_limit_when_not_configured(self):
        user = make_user(Role.MANAGER, "mgr")
        for _ in range(15):
            self.assertEqual(self.login(user, password="wrong-password").status_code, 401)

    def test_failed_logins_are_logged_without_the_password(self):
        make_user(Role.DRIVER, "drv")
        with self.assertLogs("vetri.security", level=logging.WARNING) as logs:
            self.client.post(reverse("auth-login"), {"username": "drv", "password": "my-secret-guess"}, format="json")
        text = "\n".join(logs.output)
        self.assertIn("Failed login", text)
        self.assertIn("drv", text)
        self.assertNotIn("my-secret-guess", text)


class ApiThrottleTests(ThrottleTestBase):
    @override_settings(API_THROTTLE_RATE="3/min")
    def test_per_user_limit(self):
        first, second = make_user(Role.MANAGER, "mgr"), make_user(Role.MANAGER, "mgr2")
        self.auth(first)
        for _ in range(3):
            self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)
        resp = self.client.get(reverse("auth-me"))
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["error"]["code"], "throttled")
        self.auth(second)  # another user has their own allowance
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)

    @override_settings(API_THROTTLE_RATE="2/min")
    def test_anonymous_callers_are_limited_per_address(self):
        self.assertEqual(self.client.get(reverse("health")).status_code, 200)
        self.assertEqual(self.client.get(reverse("health")).status_code, 200)
        self.assertEqual(self.client.get(reverse("health")).status_code, 429)

    def test_no_limit_when_not_configured(self):
        for _ in range(20):
            self.assertEqual(self.client.get(reverse("health")).status_code, 200)


class SecurityHeaderTests(APITestCase):
    def test_api_responses_are_not_cacheable(self):
        resp = self.client.get(reverse("health"))
        self.assertEqual(resp["Cache-Control"], "no-store")
        self.assertEqual(resp["Pragma"], "no-cache")

    def test_standard_security_headers(self):
        resp = self.client.get(reverse("health"))
        self.assertEqual(resp["X-Content-Type-Options"], "nosniff")
        self.assertEqual(resp["X-Frame-Options"], "DENY")
        self.assertEqual(resp["Referrer-Policy"], "same-origin")


class ApiDocsGatingTests(APITestCase):
    def test_docs_available_when_enabled(self):
        self.assertEqual(self.client.get(reverse("schema")).status_code, 200)
        self.assertEqual(self.client.get(reverse("swagger-ui")).status_code, 200)

    @override_settings(API_DOCS_ENABLED=False)
    def test_docs_hidden_when_disabled(self):
        self.assertEqual(self.client.get(reverse("schema")).status_code, 403)
        self.assertEqual(self.client.get(reverse("swagger-ui")).status_code, 403)


class SystemCheckTests(TestCase):
    def test_django_system_checks_pass(self):
        call_command("check", stdout=StringIO(), stderr=StringIO())


class PasswordPolicyTests(AuthMixin, APITestCase):
    def test_ten_characters_minimum(self):
        self.auth(make_user(Role.ADMIN, "adm"))
        base = {"username": "newuser", "email": "newuser@example.com", "role": Role.DRIVER}
        short = self.client.post(reverse("user-list"), {**base, "password": "Ab1!xyzq9"}, format="json")  # 9 chars
        self.assertEqual(short.status_code, 400)
        self.assertIn("password", short.data["error"]["details"])
        ok = self.client.post(reverse("user-list"), {**base, "password": "Ab1!xyzq9Z"}, format="json")  # 10 chars
        self.assertEqual(ok.status_code, 201, ok.data)


class UploadContentCheckTests(AuthMixin, APITestCase):
    def test_content_must_match_the_extension(self):
        validate_upload(SimpleUploadedFile("a.pdf", b"%PDF-1.7 data"))
        validate_upload(SimpleUploadedFile("a.png", b"\x89PNG\r\n\x1a\n data"))
        validate_upload(SimpleUploadedFile("a.jpg", b"\xff\xd8\xff\xe0 data"))
        validate_upload(SimpleUploadedFile("a.jpeg", b"\xff\xd8\xff\xe1 data"))
        from django.core.exceptions import ValidationError

        for name, content in (("evil.pdf", b"MZ\x90\x00 program"), ("photo.png", b"%PDF-1.4"),
                              ("scan.jpg", b"\x89PNG\r\n\x1a\n"), ("empty.pdf", b"")):
            with self.subTest(file=name), self.assertRaises(ValidationError):
                validate_upload(SimpleUploadedFile(name, content))

    @override_settings(ALLOWED_UPLOAD_EXTENSIONS=["pdf", "txt"])
    def test_extensions_without_a_known_signature_are_not_content_checked(self):
        validate_upload(SimpleUploadedFile("notes.txt", b"plain text"))

    def test_api_rejects_a_disguised_executable(self):
        manager = make_user(Role.MANAGER, "mgr")
        driver = make_driver("UP1")
        self.auth(manager)
        resp = self.client.post(
            reverse("document-list"),
            {"driver": driver.pk, "document_type": "LICENSE",
             "file": SimpleUploadedFile("licence.pdf", b"MZ\x90\x00 not a pdf", content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("file", resp.data["error"]["details"])


class SeedDemoDataTests(AuthMixin, APITestCase):
    @override_settings(DEBUG=True)
    def test_seed_creates_demo_data_and_is_idempotent(self):
        call_command("seed_demo_data", verbosity=0, stdout=StringIO())
        call_command("seed_demo_data", verbosity=0, stdout=StringIO())
        self.assertEqual(User.objects.count(), 6)
        self.assertEqual(DriverProfile.objects.count(), 2)
        self.assertEqual(Vehicle.objects.count(), 3)
        self.assertEqual(Mechanic.objects.count(), 2)

    @override_settings(DEBUG=True)
    def test_seeded_driver_can_log_in_and_see_their_profile(self):
        import os

        call_command("seed_demo_data", verbosity=0, stdout=StringIO())
        user = User.objects.get(username="driver1")
        password = os.environ.get("SEED_DEFAULT_PASSWORD", "ChangeMe@12345")
        resp = self.client.post(reverse("auth-login"), {"username": "driver1", "password": password}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        me = self.client.get(reverse("driver-me"))
        self.assertEqual((me.status_code, me.data["employee_code"]), (200, "EMP-D001"))
        self.assertEqual(me.data["user"]["id"], user.pk)

    @override_settings(DEBUG=False)
    def test_refuses_when_debug_is_off(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo_data", verbosity=0, stdout=StringIO())
        self.assertEqual(DriverProfile.objects.count(), 0)

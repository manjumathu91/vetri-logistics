from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.constants import Role
from apps.accounts.models import User


class SecurityHeaderTests(TestCase):
    def test_csp_on_dashboard_pages(self):
        response = self.client.get("/login/")
        self.assertIn("script-src 'self' https://cdn.jsdelivr.net", response["Content-Security-Policy"])

    def test_csrf_cookie_is_http_only(self):
        self.assertTrue(self.client.get("/login/").cookies["csrftoken"]["httponly"])

    @override_settings(SECURE_HSTS_SECONDS=31536000, SECURE_HSTS_INCLUDE_SUBDOMAINS=True)
    def test_hsts_on_https(self):
        response = self.client.get("/login/", secure=True)
        self.assertEqual(response["Strict-Transport-Security"], "max-age=31536000; includeSubDomains")

    def test_csv_export_needs_login_and_works_with_the_web_session(self):
        url = "/api/v1/reports/trips-summary/?export=csv"
        self.assertEqual(self.client.get(url).status_code, 401)
        user = User.objects.create_user(username="csvadmin", password="Str0ng-Test-Pass!", role=Role.ADMIN,
                                        email="csv@example.com")
        self.client.force_login(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))

    def test_lists_can_be_filtered_by_created_date(self):
        user = User.objects.create_user(username="datefilter", password="Str0ng-Test-Pass!", role=Role.ADMIN,
                                        email="df@example.com")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/api/v1/users/?created_from=2999-01-01").json()["count"], 0)
        self.assertEqual(self.client.get("/api/v1/users/?created_to=2999-01-01").json()["count"], 1)
        self.assertEqual(self.client.get("/api/v1/users/?created_from=2026-13-45").status_code, 200)

    def test_admin_can_edit_own_profile_but_driver_cannot_rename(self):
        admin = User.objects.create_user(username="me_admin", password="Str0ng-Test-Pass!", role=Role.ADMIN,
                                         email="me@example.com")
        self.client.force_login(admin)
        self.assertEqual(self.client.get("/app/admin/profile/").status_code, 200)
        response = self.client.patch("/api/v1/auth/me/", {"username": "me_admin2"}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        driver = User.objects.create_user(username="me_driver", password="Str0ng-Test-Pass!", role=Role.DRIVER,
                                          email="d@example.com", phone="+919876500011")
        api = APIClient()  # drivers use the mobile app, not a web session
        api.force_authenticate(driver)
        response = api.patch("/api/v1/auth/me/", {"username": "other"}, format="json")
        self.assertEqual(response.status_code, 400)

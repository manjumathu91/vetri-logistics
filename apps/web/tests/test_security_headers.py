from django.test import TestCase, override_settings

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

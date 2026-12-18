from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user
from apps.drivers.models import DriverProfile

STRONG = "Fr3sh!Account#2026"


def profile_payload(**over):
    data = {
        "employee_code": "emp100",
        "license_number": "TN 01-2020-0001",
        "license_type": "HMV",
        "license_expiry": str(timezone.localdate() + timedelta(days=400)),
        "date_of_birth": "1990-05-10",
        "city": "Chennai",
        "emergency_contact_name": "Lakshmi",
        "emergency_contact_relationship": "Spouse",
        "emergency_contact_phone": "+919876500001",
    }
    data.update(over)
    return data


class DriverPermissionTests(AuthMixin, APITestCase):
    def setUp(self):
        self.driver = make_driver("D1")
        self.other = make_driver("D2")

    def test_anonymous_denied(self):
        self.assertEqual(self.client.get(reverse("driver-list")).status_code, 401)

    def test_admin_and_manager_can_write(self):
        for role in (Role.ADMIN, Role.MANAGER):
            with self.subTest(role=role):
                self.auth(make_user(role, f"w_{role.lower()}"))
                new_user = make_user(Role.DRIVER, f"nd_{role.lower()}")
                resp = self.client.post(
                    reverse("driver-list"),
                    profile_payload(
                        user=new_user.pk,
                        employee_code=f"E{role}",
                        license_number=f"LIC{role}",
                    ),
                    format="json",
                )
                self.assertEqual(resp.status_code, 201, resp.data)

    def test_supervisor_reads_but_cannot_write(self):
        self.auth(make_user(Role.SUPERVISOR, "sup"))
        self.assertEqual(self.client.get(reverse("driver-list")).data["count"], 2)
        self.assertEqual(self.client.get(reverse("driver-detail", args=[self.driver.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("driver-list"), {}, format="json").status_code, 403)
        self.assertEqual(
            self.client.patch(reverse("driver-detail", args=[self.driver.pk]), {"city": "X"}, format="json").status_code,
            403,
        )
        self.assertEqual(self.client.delete(reverse("driver-detail", args=[self.driver.pk])).status_code, 403)

    def test_driver_sees_only_own_profile(self):
        self.auth(self.driver.user)
        resp = self.client.get(reverse("driver-list"))
        self.assertEqual(resp.data["count"], 1)
        self.assertEqual(resp.data["results"][0]["id"], self.driver.pk)
        self.assertEqual(self.client.get(reverse("driver-detail", args=[self.other.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("driver-detail", args=[self.driver.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("driver-list"), {}, format="json").status_code, 403)

    def test_me_endpoint(self):
        self.auth(self.driver.user)
        resp = self.client.get(reverse("driver-me"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["employee_code"], "D1")
        self.auth(make_user(Role.MANAGER, "mgr"))
        self.assertEqual(self.client.get(reverse("driver-me")).status_code, 403)

    def test_me_without_profile_is_404(self):
        self.auth(make_user(Role.DRIVER, "noprofile"))
        self.assertEqual(self.client.get(reverse("driver-me")).status_code, 404)


class DriverCreateTests(AuthMixin, APITestCase):
    def setUp(self):
        self.auth(make_user(Role.MANAGER, "mgr"))

    def test_create_with_new_user_creates_login_and_profile(self):
        resp = self.client.post(
            reverse("driver-list"),
            profile_payload(new_user={
                "username": "ravi", "email": "ravi@example.com", "password": STRONG,
                "first_name": "Ravi", "phone": "+919000011111",
            }),
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["employee_code"], "EMP100")  # normalised
        self.assertEqual(resp.data["license_number"], "TN01-20200001".replace("-", ""))
        self.assertEqual(resp.data["user"]["role"], Role.DRIVER)
        self.client.credentials()
        login = self.client.post(reverse("auth-login"), {"username": "ravi", "password": STRONG}, format="json")
        self.assertEqual(login.status_code, 200)

    def test_must_provide_exactly_one_user_source(self):
        resp = self.client.post(reverse("driver-list"), profile_payload(), format="json")
        self.assertEqual(resp.status_code, 400)

    def test_user_must_have_driver_role(self):
        supervisor = make_user(Role.SUPERVISOR, "notdriver")
        resp = self.client.post(reverse("driver-list"), profile_payload(user=supervisor.pk), format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("user", resp.data["error"]["details"])

    def test_user_cannot_have_two_profiles(self):
        existing = make_driver("D9")
        resp = self.client.post(
            reverse("driver-list"), profile_payload(user=existing.user.pk), format="json"
        )
        self.assertEqual(resp.status_code, 400)

    def test_duplicate_employee_code_and_license(self):
        make_driver("DUP")
        u1, u2 = make_user(Role.DRIVER, "x1"), make_user(Role.DRIVER, "x2")
        r1 = self.client.post(reverse("driver-list"), profile_payload(user=u1.pk, employee_code="dup"), format="json")
        self.assertEqual(r1.status_code, 400)
        self.assertIn("employee_code", r1.data["error"]["details"])
        r2 = self.client.post(
            reverse("driver-list"),
            profile_payload(user=u2.pk, license_number="UNIQUE123"),
            format="json",
        )
        self.assertEqual(r2.status_code, 201)
        u3 = make_user(Role.DRIVER, "x3")
        r3 = self.client.post(
            reverse("driver-list"),
            profile_payload(user=u3.pk, employee_code="NEW3", license_number="tn-dup-lic"),
            format="json",
        )
        self.assertEqual(r3.status_code, 400)
        self.assertIn("license_number", r3.data["error"]["details"])

    def test_underage_rejected(self):
        u = make_user(Role.DRIVER, "kid")
        resp = self.client.post(
            reverse("driver-list"),
            profile_payload(user=u.pk, date_of_birth=str(timezone.localdate() - timedelta(days=365 * 10))),
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("date_of_birth", resp.data["error"]["details"])

    def test_bad_emergency_phone(self):
        u = make_user(Role.DRIVER, "ph")
        resp = self.client.post(
            reverse("driver-list"), profile_payload(user=u.pk, emergency_contact_phone="12"), format="json"
        )
        self.assertEqual(resp.status_code, 400)

    def test_missing_required_fields(self):
        u = make_user(Role.DRIVER, "req")
        resp = self.client.post(reverse("driver-list"), {"user": u.pk}, format="json")
        self.assertEqual(resp.status_code, 400)
        for field in ("employee_code", "license_number", "license_type", "license_expiry"):
            self.assertIn(field, resp.data["error"]["details"])


class DriverUpdateAndStatusTests(AuthMixin, APITestCase):
    def setUp(self):
        self.driver = make_driver("U1")
        self.auth(make_user(Role.ADMIN, "adm"))

    def test_update_fields(self):
        resp = self.client.patch(
            reverse("driver-detail", args=[self.driver.pk]), {"city": "Madurai", "blood_group": "O+"}, format="json"
        )
        self.assertEqual(resp.status_code, 200)
        self.driver.refresh_from_db()
        self.assertEqual(self.driver.city, "Madurai")

    def test_update_keeps_own_values_valid(self):
        resp = self.client.patch(
            reverse("driver-detail", args=[self.driver.pk]),
            {"employee_code": "U1", "license_number": self.driver.license_number},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)

    def test_delete_deactivates_profile_and_login(self):
        resp = self.client.delete(reverse("driver-detail", args=[self.driver.pk]))
        self.assertEqual(resp.status_code, 204)
        self.driver.refresh_from_db()
        self.driver.user.refresh_from_db()
        self.assertEqual(self.driver.status, DriverProfile.Status.INACTIVE)
        self.assertFalse(self.driver.user.is_active)
        self.client.credentials()
        self.assertEqual(self.login(self.driver.user).status_code, 401)

    def test_reactivating_restores_login(self):
        self.client.delete(reverse("driver-detail", args=[self.driver.pk]))
        resp = self.client.patch(
            reverse("driver-detail", args=[self.driver.pk]), {"status": "ACTIVE"}, format="json"
        )
        self.assertEqual(resp.status_code, 200)
        self.client.credentials()
        self.assertEqual(self.login(self.driver.user).status_code, 200)

    def test_on_leave_keeps_login(self):
        self.client.patch(reverse("driver-detail", args=[self.driver.pk]), {"status": "ON_LEAVE"}, format="json")
        self.driver.user.refresh_from_db()
        self.assertTrue(self.driver.user.is_active)


class DriverFilterTests(AuthMixin, APITestCase):
    def setUp(self):
        today = timezone.localdate()
        self.expired = make_driver("F1", license_expiry=today - timedelta(days=5))
        self.soon = make_driver("F2", license_expiry=today + timedelta(days=10))
        self.later = make_driver("F3", license_expiry=today + timedelta(days=200), city="Salem")
        self.auth(make_user(Role.MANAGER, "mgr"))

    def ids(self, **params):
        resp = self.client.get(reverse("driver-list"), params)
        self.assertEqual(resp.status_code, 200, resp.data)
        return {r["id"] for r in resp.data["results"]}

    def test_expired_filter(self):
        self.assertEqual(self.ids(license_expired="true"), {self.expired.pk})

    def test_expiring_filter(self):
        self.assertEqual(self.ids(license_expiring_in=30), {self.soon.pk})

    def test_city_filter_and_search(self):
        self.assertEqual(self.ids(city="Salem"), {self.later.pk})
        self.assertEqual(self.ids(search="F2"), {self.soon.pk})

    def test_flags_in_response(self):
        resp = self.client.get(reverse("driver-detail", args=[self.expired.pk]))
        self.assertTrue(resp.data["license_expired"])
        self.assertEqual(resp.data["license_days_to_expiry"], -5)

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user, make_vehicle
from apps.vehicles.models import Vehicle


def vehicle_payload(**over):
    data = {"registration_number": "tn 01 ab 1234", "vehicle_type": "TRUCK", "make": "Tata",
            "model": "LPT 1613", "year_of_manufacture": 2020, "capacity_tons": "16.00"}
    data.update(over)
    return data


class VehiclePermissionTests(AuthMixin, APITestCase):
    def setUp(self):
        self.vehicle = make_vehicle()

    def test_admin_manager_write(self):
        for i, role in enumerate((Role.ADMIN, Role.MANAGER)):
            with self.subTest(role=role):
                self.auth(make_user(role, f"w{i}"))
                resp = self.client.post(
                    reverse("vehicle-list"), vehicle_payload(registration_number=f"TN09XY10{i}0"), format="json"
                )
                self.assertEqual(resp.status_code, 201, resp.data)

    def test_supervisor_read_only(self):
        self.auth(make_user(Role.SUPERVISOR, "sup"))
        self.assertEqual(self.client.get(reverse("vehicle-list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("vehicle-detail", args=[self.vehicle.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("vehicle-list"), vehicle_payload(), format="json").status_code, 403)
        self.assertEqual(self.client.delete(reverse("vehicle-detail", args=[self.vehicle.pk])).status_code, 403)

    def test_driver_has_no_access(self):
        self.auth(make_driver("V1").user)
        self.assertEqual(self.client.get(reverse("vehicle-list")).status_code, 403)
        self.assertEqual(self.client.post(reverse("vehicle-list"), vehicle_payload(), format="json").status_code, 403)

    def test_anonymous_denied(self):
        self.assertEqual(self.client.get(reverse("vehicle-list")).status_code, 401)


class VehicleValidationTests(AuthMixin, APITestCase):
    def setUp(self):
        self.auth(make_user(Role.MANAGER, "mgr"))

    def test_registration_normalised(self):
        resp = self.client.post(reverse("vehicle-list"), vehicle_payload(), format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["registration_number"], "TN01AB1234")

    def test_duplicate_registration_any_format(self):
        make_vehicle("TN01AB1234")
        resp = self.client.post(reverse("vehicle-list"), vehicle_payload(), format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("registration_number", resp.data["error"]["details"])

    def test_invalid_registration(self):
        resp = self.client.post(reverse("vehicle-list"), vehicle_payload(registration_number="A!"), format="json")
        self.assertEqual(resp.status_code, 400)

    def test_year_and_capacity_validation(self):
        r1 = self.client.post(reverse("vehicle-list"), vehicle_payload(year_of_manufacture=1950), format="json")
        self.assertEqual(r1.status_code, 400)
        r2 = self.client.post(
            reverse("vehicle-list"), vehicle_payload(registration_number="TN02CD5678", capacity_tons="0"), format="json"
        )
        self.assertEqual(r2.status_code, 400)

    def test_invalid_vehicle_type(self):
        resp = self.client.post(reverse("vehicle-list"), vehicle_payload(vehicle_type="SPACESHIP"), format="json")
        self.assertEqual(resp.status_code, 400)

    def test_odometer_cannot_decrease(self):
        v = make_vehicle("TN05ZZ0001", current_odometer_km=5000)
        url = reverse("vehicle-detail", args=[v.pk])
        self.assertEqual(self.client.patch(url, {"current_odometer_km": 4000}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"current_odometer_km": 6000}, format="json").status_code, 200)

    def test_update_keeps_same_registration(self):
        v = make_vehicle("TN05ZZ0002")
        resp = self.client.patch(
            reverse("vehicle-detail", args=[v.pk]), {"registration_number": "tn05zz0002", "make": "Ashok"}, format="json"
        )
        self.assertEqual(resp.status_code, 200, resp.data)

    def test_delete_marks_inactive(self):
        v = make_vehicle("TN05ZZ0003")
        self.assertEqual(self.client.delete(reverse("vehicle-detail", args=[v.pk])).status_code, 204)
        v.refresh_from_db()
        self.assertEqual(v.status, Vehicle.Status.INACTIVE)


class VehicleComplianceTests(AuthMixin, APITestCase):
    def setUp(self):
        today = timezone.localdate()
        self.bad = make_vehicle("TN10AA0001", insurance_expiry=today - timedelta(days=2))
        self.soon = make_vehicle("TN10AA0002", fitness_expiry=today + timedelta(days=15))
        self.fine = make_vehicle("TN10AA0003", insurance_expiry=today + timedelta(days=300))
        self.auth(make_user(Role.MANAGER, "mgr"))

    def ids(self, **params):
        resp = self.client.get(reverse("vehicle-list"), params)
        self.assertEqual(resp.status_code, 200, resp.data)
        return {r["id"] for r in resp.data["results"]}

    def test_expired_filter(self):
        self.assertEqual(self.ids(expired="true"), {self.bad.pk})

    def test_expiring_filter(self):
        self.assertEqual(self.ids(expiring_in=30), {self.soon.pk})

    def test_alerts_in_response(self):
        resp = self.client.get(reverse("vehicle-detail", args=[self.bad.pk]))
        alert = resp.data["compliance_alerts"][0]
        self.assertEqual(alert["field"], "insurance_expiry")
        self.assertEqual(alert["status"], "EXPIRED")
        resp = self.client.get(reverse("vehicle-detail", args=[self.fine.pk]))
        self.assertEqual(resp.data["compliance_alerts"], [])

    def test_search(self):
        self.assertEqual(self.ids(search="AA0002"), {self.soon.pk})

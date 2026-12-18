"""Driver emergency contact: mandatory name/relationship/primary phone, optional alternate, restricted visibility."""
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user
from apps.drivers.models import DriverProfile
from apps.trips.tests.helpers import TripBase

from .test_drivers import profile_payload

EMERGENCY = ("emergency_contact_name", "emergency_contact_relationship",
             "emergency_contact_phone", "emergency_contact_alt_phone")


class EmergencyValidationTests(AuthMixin, APITestCase):
    def setUp(self):
        self.auth(make_user(Role.ADMIN, "adm"))

    def create(self, expect=None, **over):
        self.n = getattr(self, "n", 0) + 1
        u = make_user(Role.DRIVER, f"emg{self.n}")
        over.setdefault("employee_code", f"EC{self.n}")
        over.setdefault("license_number", f"LN{self.n}")
        resp = self.client.post(reverse("driver-list"), profile_payload(user=u.pk, **over), format="json")
        if expect:
            self.assertEqual(resp.status_code, expect, resp.data)
        return resp

    def test_create_with_all_mandatory_fields_and_no_alternate(self):
        resp = self.create(expect=201)
        self.assertEqual(resp.data["emergency_contact_relationship"], "Spouse")
        self.assertEqual(resp.data["emergency_contact_alt_phone"], "")

    def test_each_mandatory_field_is_required_on_create(self):
        for field in EMERGENCY[:3]:
            with self.subTest(field=field):
                over = {field: ""}
                resp = self.create(**over)
                self.assertEqual(resp.status_code, 400)
                self.assertIn(field, resp.data["error"]["details"])

    def test_phone_format_validated_for_primary_and_alternate(self):
        for field in ("emergency_contact_phone", "emergency_contact_alt_phone"):
            with self.subTest(field=field):
                resp = self.create(**{field: "12ab"})
                self.assertEqual(resp.status_code, 400)
                self.assertIn(field, resp.data["error"]["details"])

    def test_alternate_must_differ_from_primary(self):
        resp = self.create(emergency_contact_alt_phone="+919876500001")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("emergency_contact_alt_phone", resp.data["error"]["details"])

    def test_valid_alternate_saved(self):
        resp = self.create(emergency_contact_alt_phone="9876500099")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["emergency_contact_alt_phone"], "9876500099")

    def test_update_cannot_blank_a_mandatory_field(self):
        pk = self.create(expect=201).data["id"]
        resp = self.client.patch(reverse("driver-detail", args=[pk]), {"emergency_contact_relationship": ""}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(DriverProfile.objects.get(pk=pk).emergency_contact_relationship, "Spouse")

    def test_legacy_driver_without_contact_stays_editable_until_contact_is_touched(self):
        legacy = make_driver("LEG")  # created before the new fields existed: all blank
        url = reverse("driver-detail", args=[legacy.pk])
        self.assertEqual(self.client.patch(url, {"city": "Salem"}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(url, {"emergency_contact_name": "Raja"}, format="json").status_code, 400)
        full = {"emergency_contact_name": "Raja", "emergency_contact_relationship": "Brother",
                "emergency_contact_phone": "9876512345"}
        self.assertEqual(self.client.patch(url, full, format="json").status_code, 200)
        legacy.refresh_from_db()
        self.assertEqual(legacy.city, "Salem")
        self.assertEqual(legacy.emergency_contact_relationship, "Brother")


class EmergencyVisibilityTests(TripBase):
    def setUp(self):
        super().setUp()
        for d in (self.driver, self.driver2):
            d.emergency_contact_name, d.emergency_contact_relationship = "Lakshmi", "Spouse"
            d.emergency_contact_phone = "9876500001"
            d.save()
        self.trip = self.verified()  # supervisor `sup` + driver T1

    def detail(self, user, driver):
        self.auth(user)
        return self.client.get(reverse("driver-detail", args=[driver.pk]))

    def test_admin_manager_see_all_contacts(self):
        for user in (self.admin, self.manager):
            resp = self.detail(user, self.driver2)
            self.assertEqual(resp.data["emergency_contact_name"], "Lakshmi")

    def test_assigned_supervisor_sees_only_their_trip_drivers(self):
        self.assertEqual(self.detail(self.supervisor, self.driver).data["emergency_contact_phone"], "9876500001")
        hidden = self.detail(self.supervisor, self.driver2).data
        self.assertFalse(any(f in hidden for f in EMERGENCY))
        self.assertFalse(any(f in self.detail(self.supervisor2, self.driver).data for f in EMERGENCY))

    def test_list_applies_the_same_rule(self):
        self.auth(self.supervisor)
        rows = {r["id"]: r for r in self.client.get(reverse("driver-list")).data["results"]}
        self.assertIn("emergency_contact_name", rows[self.driver.pk])
        self.assertNotIn("emergency_contact_name", rows[self.driver2.pk])

    def test_driver_sees_own_only(self):
        self.auth(self.driver.user)
        me = self.client.get(reverse("driver-me")).data
        self.assertEqual(me["emergency_contact_relationship"], "Spouse")
        self.assertEqual(self.detail(self.driver.user, self.driver2).status_code, 404)

    def test_trip_payload_does_not_leak_contact(self):
        resp = self.call(self.supervisor, "trip-detail", self.trip, method="get", expect=200)
        self.assertNotIn("emergency_contact", str(resp.data))

from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_mechanic, make_user


def mech_payload(**over):
    data = {"name": "Selvam", "phone": "+919876511111", "shop_name": "Selvam Motors",
            "city": "Coimbatore", "specialization": "Engine"}
    data.update(over)
    return data


class MechanicTests(AuthMixin, APITestCase):
    def setUp(self):
        self.mechanic = make_mechanic()

    def test_admin_manager_crud(self):
        for i, role in enumerate((Role.ADMIN, Role.MANAGER)):
            with self.subTest(role=role):
                self.auth(make_user(role, f"w{i}"))
                resp = self.client.post(reverse("mechanic-list"), mech_payload(name=f"M{i}"), format="json")
                self.assertEqual(resp.status_code, 201, resp.data)
                url = reverse("mechanic-detail", args=[resp.data["id"]])
                self.assertEqual(self.client.patch(url, {"city": "Erode"}, format="json").status_code, 200)

    def test_supervisor_read_only(self):
        self.auth(make_user(Role.SUPERVISOR, "sup"))
        self.assertEqual(self.client.get(reverse("mechanic-list")).data["count"], 1)
        self.assertEqual(self.client.post(reverse("mechanic-list"), mech_payload(), format="json").status_code, 403)
        self.assertEqual(self.client.delete(reverse("mechanic-detail", args=[self.mechanic.pk])).status_code, 403)

    def test_driver_denied(self):
        self.auth(make_driver("M1").user)
        self.assertEqual(self.client.get(reverse("mechanic-list")).status_code, 403)

    def test_validation(self):
        self.auth(make_user(Role.MANAGER, "mgr"))
        self.assertEqual(self.client.post(reverse("mechanic-list"), mech_payload(phone="abc"), format="json").status_code, 400)
        self.assertEqual(self.client.post(reverse("mechanic-list"), mech_payload(name="   "), format="json").status_code, 400)
        self.assertEqual(self.client.post(reverse("mechanic-list"), {"name": "NoPhone"}, format="json").status_code, 400)

    def test_delete_deactivates_and_filter(self):
        self.auth(make_user(Role.MANAGER, "mgr"))
        self.assertEqual(self.client.delete(reverse("mechanic-detail", args=[self.mechanic.pk])).status_code, 204)
        self.mechanic.refresh_from_db()
        self.assertFalse(self.mechanic.is_active)
        resp = self.client.get(reverse("mechanic-list"), {"is_active": "true"})
        self.assertEqual(resp.data["count"], 0)
        resp = self.client.get(reverse("mechanic-list"), {"search": "Murugan"})
        self.assertEqual(resp.data["count"], 1)

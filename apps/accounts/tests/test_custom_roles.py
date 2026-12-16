from django.urls import reverse
from rest_framework.test import APITestCase

from apps.accounts.models import CustomRole
from apps.core.constants import Role
from apps.core.testing import make_user


class CustomRoleTests(APITestCase):
    def setUp(self):
        self.admin = make_user(Role.ADMIN, "adm")
        self.manager = make_user(Role.MANAGER, "mgr")

    def as_(self, user):
        self.client.force_authenticate(user)
        return self.client

    def new_user(self, user, **data):
        body = {"username": "u1", "email": "u1@example.com", "password": "Str0ng!Pass#2026", **data}
        return self.as_(user).post(reverse("user-list"), body, format="json")

    def role(self, name="Dispatcher", base=Role.SUPERVISOR):
        return CustomRole.objects.create(name=name, base_role=base)

    def test_admin_adds_a_role_and_gives_it_to_a_user_who_gets_the_base_access(self):
        r = self.as_(self.admin).post(reverse("customrole-list"), {"name": "Accountant", "base_role": "MANAGER"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        resp = self.new_user(self.admin, custom_role=r.data["id"])
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual((resp.data["role"], resp.data["custom_role_name"]), ("MANAGER", "Accountant"))

    def test_user_still_needs_a_role_of_some_kind(self):
        self.assertEqual(self.new_user(self.admin).status_code, 400)

    def test_manager_cannot_create_or_edit_roles(self):
        r = self.as_(self.manager).post(reverse("customrole-list"), {"name": "X", "base_role": "DRIVER"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_manager_only_sees_and_can_use_driver_supervisor_based_roles(self):
        ok, bad = self.role("Dispatcher", Role.SUPERVISOR), self.role("Boss", Role.ADMIN)
        names = [x["name"] for x in self.as_(self.manager).get(reverse("customrole-list")).data["results"]]
        self.assertEqual(names, ["Dispatcher"])
        self.assertEqual(self.new_user(self.manager, custom_role=bad.pk).status_code, 403)
        self.assertEqual(self.new_user(self.manager, custom_role=ok.pk).status_code, 201)

    def test_name_cannot_copy_a_builtin_role_and_must_be_unique(self):
        c = self.as_(self.admin)
        self.assertEqual(c.post(reverse("customrole-list"), {"name": "Admin", "base_role": "DRIVER"}, format="json").status_code, 400)
        self.role("Clerk")
        self.assertEqual(c.post(reverse("customrole-list"), {"name": "Clerk", "base_role": "DRIVER"}, format="json").status_code, 400)

    def test_inactive_role_cannot_be_assigned(self):
        cr = self.role()
        cr.is_active = False
        cr.save()
        self.assertEqual(self.new_user(self.admin, custom_role=cr.pk).status_code, 400)

    def test_removing_a_role_in_use_switches_it_off_instead(self):
        cr = self.role()
        self.new_user(self.admin, custom_role=cr.pk)
        self.assertEqual(self.as_(self.admin).delete(reverse("customrole-detail", args=[cr.pk])).status_code, 204)
        cr.refresh_from_db()
        self.assertFalse(cr.is_active)
        empty = self.role("Spare")
        self.as_(self.admin).delete(reverse("customrole-detail", args=[empty.pk]))
        self.assertFalse(CustomRole.objects.filter(pk=empty.pk).exists())

    def test_base_access_cannot_change_while_people_hold_the_role(self):
        cr = self.role()
        self.new_user(self.admin, custom_role=cr.pk)
        r = self.as_(self.admin).patch(reverse("customrole-detail", args=[cr.pk]), {"base_role": "DRIVER"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_changing_a_user_to_a_custom_role_updates_their_access(self):
        u = self.new_user(self.admin, role="DRIVER", phone="9876543210").data["id"]
        cr = self.role("Dispatcher", Role.SUPERVISOR)
        r = self.as_(self.admin).patch(reverse("user-detail", args=[u]), {"custom_role": cr.pk}, format="json")
        self.assertEqual((r.status_code, r.data["role"]), (200, "SUPERVISOR"))

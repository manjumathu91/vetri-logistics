import os

from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.core.constants import Role
from apps.core.testing import PASSWORD, AuthMixin, make_user

STRONG = "Fr3sh!Account#2026"


def new_user_payload(**over):
    data = {
        "username": "newdriver",
        "email": "newdriver@example.com",
        "first_name": "New",
        "last_name": "Driver",
        "phone": "+919876500000",
        "role": Role.DRIVER,
        "password": STRONG,
    }
    data.update(over)
    return data


class UserPermissionTests(AuthMixin, APITestCase):
    def test_non_admin_roles_are_forbidden(self):
        target = make_user(Role.DRIVER, "target")
        for role in (Role.SUPERVISOR, Role.DRIVER):  # Managers have their own, narrower access: see ManagerUserManagementTests
            with self.subTest(role=role):
                self.auth(make_user(role, f"actor_{role.lower()}"))
                self.assertEqual(self.client.get(reverse("user-list")).status_code, 403)
                self.assertEqual(
                    self.client.post(reverse("user-list"), new_user_payload(), format="json").status_code, 403
                )
                self.assertEqual(
                    self.client.delete(reverse("user-detail", args=[target.pk])).status_code, 403
                )
        self.assertFalse(User.objects.filter(username="newdriver").exists())

    def test_anonymous_gets_401(self):
        self.assertEqual(self.client.get(reverse("user-list")).status_code, 401)


class UserManagementTests(AuthMixin, APITestCase):
    def setUp(self):
        self.admin = make_user(Role.ADMIN, "admin")
        self.auth(self.admin)

    def test_create_user_for_each_role(self):
        for i, role in enumerate(Role.values):
            with self.subTest(role=role):
                resp = self.client.post(
                    reverse("user-list"),
                    new_user_payload(username=f"u{i}", email=f"u{i}@example.com", role=role, phone=f"+91987650{i:04d}"),
                    format="json",
                )
                self.assertEqual(resp.status_code, 201, resp.data)
                self.assertEqual(resp.data["role"], role)
                self.assertNotIn("password", resp.data)
        created = User.objects.get(username="u0")
        self.assertTrue(created.check_password(STRONG))

    def test_duplicate_email_rejected_case_insensitive(self):
        self.client.post(reverse("user-list"), new_user_payload(), format="json")
        resp = self.client.post(
            reverse("user-list"),
            new_user_payload(username="other", email="NEWDRIVER@example.com"),
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("email", resp.data["error"]["details"])

    def test_weak_password_rejected(self):
        resp = self.client.post(reverse("user-list"), new_user_payload(password="123"), format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("password", resp.data["error"]["details"])

    def test_invalid_role_rejected(self):
        resp = self.client.post(reverse("user-list"), new_user_payload(role="OWNER"), format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("role", resp.data["error"]["details"])

    def test_list_filter_and_search(self):
        make_user(Role.DRIVER, "drv_a")
        make_user(Role.DRIVER, "drv_b")
        make_user(Role.MANAGER, "mgr_a")
        resp = self.client.get(reverse("user-list"), {"role": Role.DRIVER})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["count"], 2)
        resp = self.client.get(reverse("user-list"), {"search": "mgr_a"})
        self.assertEqual(resp.data["count"], 1)

    def test_update_role_and_phone(self):
        user = make_user(Role.DRIVER, "promote")
        resp = self.client.patch(
            reverse("user-detail", args=[user.pk]),
            {"role": Role.SUPERVISOR, "phone": "+919111111111"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.role, Role.SUPERVISOR)

    def test_admin_cannot_change_own_role_or_deactivate_self(self):
        url = reverse("user-detail", args=[self.admin.pk])
        self.assertEqual(self.client.patch(url, {"role": Role.MANAGER}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"is_active": False}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 400)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, Role.ADMIN)

    def test_delete_deactivates_and_blocks_login(self):
        user = make_user(Role.DRIVER, "leaver")
        self.client.credentials()
        old_tokens = self.login(user).data
        self.auth(self.admin)
        resp = self.client.delete(reverse("user-detail", args=[user.pk]))
        self.assertEqual(resp.status_code, 204)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.client.credentials()
        self.assertEqual(self.login(user).status_code, 401)
        refresh = self.client.post(reverse("auth-refresh"), {"refresh": old_tokens["refresh"]}, format="json")
        self.assertEqual(refresh.status_code, 401)

    def test_admin_reset_password(self):
        user = make_user(Role.SUPERVISOR, "forgot")
        resp = self.client.post(
            reverse("user-reset-password", args=[user.pk]), {"new_password": STRONG}, format="json"
        )
        self.assertEqual(resp.status_code, 200)
        self.client.credentials()
        self.assertEqual(self.login(user, password=PASSWORD).status_code, 401)
        self.assertEqual(self.login(user, password=STRONG).status_code, 200)

    def test_admin_reset_password_rejects_weak(self):
        user = make_user(Role.SUPERVISOR, "forgot2")
        resp = self.client.post(
            reverse("user-reset-password", args=[user.pk]), {"new_password": "abc"}, format="json"
        )
        self.assertEqual(resp.status_code, 400)


class SeedCommandTests(AuthMixin, APITestCase):
    @override_settings(DEBUG=True)
    def test_seed_creates_all_roles_and_is_idempotent(self):
        call_command("seed_dev_data", verbosity=0)
        call_command("seed_dev_data", verbosity=0)
        self.assertEqual(User.objects.count(), 6)
        for role in Role.values:
            self.assertTrue(User.objects.filter(role=role).exists())
        user = User.objects.get(username="manager1")
        self.assertEqual(self.login(user, password=os.environ.get("SEED_DEFAULT_PASSWORD", "ChangeMe@12345")).status_code, 200)

    @override_settings(DEBUG=False)
    def test_seed_refuses_when_debug_off(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("seed_dev_data", verbosity=0)


class ManagerUserManagementTests(AuthMixin, APITestCase):
    """A Manager manages Driver and Supervisor accounts only; Admin and Manager accounts stay out of reach."""

    def setUp(self):
        self.manager = make_user(Role.MANAGER, "mgr_scope", phone="+919100000001")
        self.other_manager = make_user(Role.MANAGER, "mgr_other", phone="+919100000002")
        self.admin = make_user(Role.ADMIN, "adm_scope", phone="+919100000003")
        self.driver = make_user(Role.DRIVER, "drv_scope", phone="+919100000004")
        self.supervisor = make_user(Role.SUPERVISOR, "sup_scope", phone="+919100000005")
        self.auth(self.manager)

    def test_list_contains_only_drivers_and_supervisors(self):
        resp = self.client.get(reverse("user-list"), {"page_size": 100})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual({u["role"] for u in resp.data["results"]}, {Role.DRIVER, Role.SUPERVISOR})
        self.assertEqual(self.client.get(reverse("user-list"), {"role": Role.ADMIN}).data["count"], 0)

    def test_cannot_see_or_touch_admin_and_manager_accounts(self):
        for target in (self.admin, self.other_manager, self.manager):
            with self.subTest(target=target.username):
                self.assertEqual(self.client.get(reverse("user-detail", args=[target.pk])).status_code, 404)
                self.assertEqual(self.client.patch(reverse("user-detail", args=[target.pk]), {"first_name": "X"}, format="json").status_code, 404)
                self.assertEqual(self.client.delete(reverse("user-detail", args=[target.pk])).status_code, 404)
                self.assertEqual(self.client.post(reverse("user-reset-password", args=[target.pk]), {"new_password": STRONG}, format="json").status_code, 404)
                target.refresh_from_db()
                self.assertTrue(target.is_active)

    def test_can_create_driver_and_supervisor_accounts(self):
        for i, role in enumerate((Role.DRIVER, Role.SUPERVISOR)):
            resp = self.client.post(reverse("user-list"), new_user_payload(role=role, username=f"made{i}", email=f"made{i}@e.com", phone=f"+91910000010{i}"), format="json")
            self.assertEqual(resp.status_code, 201, resp.data)
            self.assertEqual(resp.data["role"], role)

    def test_cannot_create_admin_or_manager_accounts(self):
        for i, role in enumerate((Role.ADMIN, Role.MANAGER)):
            resp = self.client.post(reverse("user-list"), new_user_payload(role=role, username=f"bad{i}", email=f"bad{i}@e.com", phone=f"+91910000020{i}"), format="json")
            self.assertEqual(resp.status_code, 403)
            self.assertFalse(User.objects.filter(username=f"bad{i}").exists())

    def test_cannot_promote_a_driver_to_a_privileged_role(self):
        for role in (Role.ADMIN, Role.MANAGER):
            resp = self.client.patch(reverse("user-detail", args=[self.driver.pk]), {"role": role}, format="json")
            self.assertEqual(resp.status_code, 403)
        self.driver.refresh_from_db()
        self.assertEqual(self.driver.role, Role.DRIVER)

    def test_can_edit_deactivate_and_reset_password_of_a_driver(self):
        self.assertEqual(self.client.patch(reverse("user-detail", args=[self.driver.pk]), {"first_name": "Ravi"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(reverse("user-reset-password", args=[self.driver.pk]), {"new_password": STRONG}, format="json").status_code, 200)
        self.assertEqual(self.client.delete(reverse("user-detail", args=[self.supervisor.pk])).status_code, 204)
        self.supervisor.refresh_from_db()
        self.assertFalse(self.supervisor.is_active)

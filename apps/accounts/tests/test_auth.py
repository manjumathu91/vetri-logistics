from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import PASSWORD, AuthMixin, make_user


class LoginTests(AuthMixin, APITestCase):
    def test_login_returns_tokens_and_user(self):
        user = make_user(Role.MANAGER, "mgr")
        resp = self.login(user)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("access", resp.data)
        self.assertIn("refresh", resp.data)
        self.assertEqual(resp.data["user"]["role"], Role.MANAGER)
        self.assertEqual(resp.data["user"]["username"], "mgr")

    def test_login_with_email(self):
        user = make_user(Role.DRIVER, "drv")
        resp = self.client.post(
            reverse("auth-login"), {"username": user.email.upper(), "password": PASSWORD}, format="json"
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["user"]["username"], "drv")

    def test_wrong_password_uses_error_envelope(self):
        user = make_user(Role.DRIVER)
        resp = self.login(user, password="wrong-password")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.data["error"]["code"], "no_active_account")

    def test_inactive_user_cannot_login(self):
        user = make_user(Role.DRIVER)
        user.is_active = False
        user.save()
        self.assertEqual(self.login(user).status_code, 401)

    def test_missing_fields_validation_error(self):
        resp = self.client.post(reverse("auth-login"), {}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["error"]["code"], "validation_error")

    def test_protected_endpoint_requires_token(self):
        resp = self.client.get(reverse("auth-me"))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.data["error"]["code"], "not_authenticated")


class TokenTests(AuthMixin, APITestCase):
    def test_refresh_rotates_token(self):
        user = make_user(Role.SUPERVISOR)
        tokens = self.login(user).data
        resp = self.client.post(reverse("auth-refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("access", resp.data)
        # the old refresh token was rotated and blacklisted
        again = self.client.post(reverse("auth-refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(again.status_code, 401)

    def test_logout_blacklists_refresh(self):
        user = make_user(Role.DRIVER)
        tokens = self.auth(user)
        resp = self.client.post(reverse("auth-logout"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(resp.status_code, 204)
        again = self.client.post(reverse("auth-refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(again.status_code, 401)

    def test_cannot_logout_with_someone_elses_token(self):
        victim = make_user(Role.DRIVER, "victim")
        attacker = make_user(Role.DRIVER, "attacker")
        victim_tokens = self.login(victim).data
        self.auth(attacker)
        resp = self.client.post(reverse("auth-logout"), {"refresh": victim_tokens["refresh"]}, format="json")
        self.assertEqual(resp.status_code, 403)

    def test_logout_invalid_token(self):
        self.auth(make_user(Role.DRIVER))
        resp = self.client.post(reverse("auth-logout"), {"refresh": "garbage"}, format="json")
        self.assertEqual(resp.status_code, 400)


class MeTests(AuthMixin, APITestCase):
    def test_get_me(self):
        user = make_user(Role.ADMIN, "boss")
        self.auth(user)
        resp = self.client.get(reverse("auth-me"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["username"], "boss")

    def test_patch_me_updates_allowed_fields_only(self):
        user = make_user(Role.DRIVER, "drv")
        self.auth(user)
        resp = self.client.patch(
            reverse("auth-me"),
            {"first_name": "Ravi", "phone": "+919876543210", "role": Role.ADMIN, "is_active": False},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.first_name, "Ravi")
        self.assertEqual(user.role, Role.DRIVER)  # role change ignored
        self.assertTrue(user.is_active)

    def test_patch_me_rejects_bad_phone(self):
        self.auth(make_user(Role.DRIVER))
        resp = self.client.patch(reverse("auth-me"), {"phone": "abc"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("phone", resp.data["error"]["details"])

    def test_patch_me_rejects_duplicate_email(self):
        make_user(Role.MANAGER, "other")
        self.auth(make_user(Role.DRIVER, "me"))
        resp = self.client.patch(reverse("auth-me"), {"email": "OTHER@example.com"}, format="json")
        self.assertEqual(resp.status_code, 400)


class ChangePasswordTests(AuthMixin, APITestCase):
    NEW = "An0ther!Strong#Pass"

    def payload(self, **over):
        data = {"old_password": PASSWORD, "new_password": self.NEW, "confirm_password": self.NEW}
        data.update(over)
        return data

    def test_change_password_success_and_revokes_tokens(self):
        user = make_user(Role.SUPERVISOR)
        tokens = self.auth(user)
        resp = self.client.post(reverse("auth-change-password"), self.payload(), format="json")
        self.assertEqual(resp.status_code, 200)
        self.logout_client()
        self.assertEqual(self.login(user).status_code, 401)  # old password no longer works
        self.assertEqual(self.login(user, password=self.NEW).status_code, 200)
        revoked = self.client.post(reverse("auth-refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(revoked.status_code, 401)

    def test_wrong_old_password(self):
        self.auth(make_user(Role.DRIVER))
        resp = self.client.post(
            reverse("auth-change-password"), self.payload(old_password="nope"), format="json"
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("old_password", resp.data["error"]["details"])

    def test_mismatched_confirmation(self):
        self.auth(make_user(Role.DRIVER))
        resp = self.client.post(
            reverse("auth-change-password"), self.payload(confirm_password="different"), format="json"
        )
        self.assertEqual(resp.status_code, 400)

    def test_weak_new_password(self):
        self.auth(make_user(Role.DRIVER))
        resp = self.client.post(
            reverse("auth-change-password"),
            self.payload(new_password="12345678", confirm_password="12345678"),
            format="json",
        )
        self.assertEqual(resp.status_code, 400)

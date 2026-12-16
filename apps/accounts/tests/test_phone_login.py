"""Phone-number login for Drivers and Trip Supervisors (username/email login stays for Admin and Manager)."""
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import PASSWORD, AuthMixin, make_user

from .test_users import new_user_payload

NUMBER = "9876543210"


class PhoneLoginTests(AuthMixin, APITestCase):
    def setUp(self):
        self.driver = make_user(Role.DRIVER, "drv", phone=f"+91{NUMBER}")
        self.supervisor = make_user(Role.SUPERVISOR, "sup", phone="+919123456780")
        self.manager = make_user(Role.MANAGER, "mgr", phone="+919000000001")
        self.admin = make_user(Role.ADMIN, "adm", phone="+919000000002")

    def phone_login(self, phone, password=PASSWORD, **extra):
        return self.client.post(reverse("auth-login"), {"phone": phone, "password": password, **extra}, format="json")

    # ---- formats
    def test_all_indian_formats_log_in_the_same_account(self):
        for typed in (NUMBER, f"+91{NUMBER}", f"91{NUMBER}", f"+91 {NUMBER[:5]} {NUMBER[5:]}", f"+91-{NUMBER}", f"0{NUMBER}"):
            with self.subTest(typed=typed):
                resp = self.phone_login(typed)
                self.assertEqual(resp.status_code, 200, resp.data)
                self.assertEqual(resp.data["user"]["username"], "drv")
                self.assertEqual(resp.data["user"]["role"], Role.DRIVER)

    def test_supervisor_logs_in_with_phone_only(self):
        resp = self.phone_login("91 91234 56780")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["user"]["role"], Role.SUPERVISOR)

    def test_account_stored_in_any_old_spelling_is_found(self):
        for stored in (NUMBER, f"91{NUMBER}", f"0{NUMBER}", f"+91{NUMBER}"):
            with self.subTest(stored=stored):
                self.driver.phone = stored
                self.driver.save()
                self.assertEqual(self.phone_login(f"+91{NUMBER}").status_code, 200)

    def test_login_does_not_rewrite_the_user_record(self):
        self.driver.phone = NUMBER  # stored as a bare 10-digit number
        self.driver.save()
        before = self.driver.__class__.objects.values().get(pk=self.driver.pk)
        before.pop("last_login")
        self.phone_login(f"+91{NUMBER}")
        after = self.driver.__class__.objects.values().get(pk=self.driver.pk)
        after.pop("last_login")
        self.assertEqual(before, after)
        self.assertEqual(self.driver.__class__.objects.count(), 4)

    # ---- tokens
    def test_jwt_access_refresh_and_logout_work_after_phone_login(self):
        tokens = self.phone_login(NUMBER).data
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        me = self.client.get(reverse("auth-me"))
        self.assertEqual((me.status_code, me.data["username"]), (200, "drv"))
        self.client.credentials()
        refreshed = self.client.post(reverse("auth-refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(refreshed.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed.data['access']}")
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)
        out = self.client.post(reverse("auth-logout"), {"refresh": refreshed.data["refresh"]}, format="json")
        self.assertEqual(out.status_code, 204)

    # ---- failures
    def test_malformed_phone_numbers_are_a_validation_error(self):
        for bad in ("98765", "5876543210", "abcdefghij", "+1 4155552671", "98765432109", "   "):
            with self.subTest(bad=bad):
                resp = self.phone_login(bad)
                self.assertEqual(resp.status_code, 400, resp.data)
                self.assertEqual(resp.data["error"]["code"], "validation_error")

    def test_wrong_password_and_unknown_number_are_indistinguishable(self):
        wrong = self.phone_login(NUMBER, "not-the-password")
        unknown = self.phone_login("9000011122")
        self.assertEqual((wrong.status_code, unknown.status_code), (401, 401))
        self.assertEqual(wrong.data["error"]["code"], "no_active_account")
        self.assertEqual(wrong.data["error"], unknown.data["error"])

    def test_inactive_account_cannot_log_in(self):
        self.driver.is_active = False
        self.driver.save()
        resp = self.phone_login(NUMBER)
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.data["error"]["code"], "no_active_account")

    def test_admin_and_manager_cannot_use_phone_login(self):
        for phone in ("9000000001", "9000000002"):
            self.assertEqual(self.phone_login(phone).status_code, 401)

    def test_admin_and_manager_keep_username_and_email_login(self):
        for user in (self.admin, self.manager):
            self.assertEqual(self.login(user).status_code, 200)
            resp = self.client.post(reverse("auth-login"), {"username": user.email, "password": PASSWORD}, format="json")
            self.assertEqual(resp.status_code, 200)

    def test_nothing_supplied_is_a_validation_error(self):
        resp = self.client.post(reverse("auth-login"), {"password": PASSWORD}, format="json")
        self.assertEqual(resp.status_code, 400)

    # ---- roles
    def test_role_must_match_when_requested(self):
        self.assertEqual(self.phone_login(NUMBER, role="DRIVER").status_code, 200)
        self.assertEqual(self.phone_login(NUMBER, role="SUPERVISOR").status_code, 401)  # driver as supervisor
        self.assertEqual(self.phone_login("9123456780", role="SUPERVISOR").status_code, 200)
        self.assertEqual(self.phone_login("9123456780", role="DRIVER").status_code, 401)  # supervisor as driver
        self.assertEqual(self.phone_login(NUMBER, role="ADMIN").status_code, 400)

    def test_tokens_carry_the_accounts_own_role(self):
        self.assertEqual(self.phone_login(NUMBER).data["user"]["role"], Role.DRIVER)
        self.assertEqual(self.phone_login("9123456780").data["user"]["role"], Role.SUPERVISOR)
        # a driver's token is rejected by supervisor-only endpoints
        token = self.phone_login(NUMBER).data["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(self.client.get(reverse("driver-available"), {"trip": 1}).status_code, 403)

    def test_a_number_shared_by_two_active_accounts_cannot_log_in(self):
        make_user(Role.SUPERVISOR, "dup", phone=NUMBER)  # legacy data: same number, other spelling
        self.assertEqual(self.phone_login(NUMBER).status_code, 401)


class PhoneOnWriteTests(AuthMixin, APITestCase):
    def setUp(self):
        self.admin = make_user(Role.ADMIN, "adm")
        self.auth(self.admin)

    def test_create_normalizes_and_stores_one_canonical_form(self):
        resp = self.client.post(reverse("user-list"), new_user_payload(phone="98765 43210"), format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["phone"], "+919876543210")

    def test_every_indian_spelling_is_accepted_and_stored_canonically(self):
        for i, typed in enumerate(("9876543210", "919876543210", "+91 98765 43210", "98765-43210", "09876543210")):
            with self.subTest(typed=typed):
                resp = self.client.post(
                    reverse("user-list"),
                    new_user_payload(phone=typed, username=f"fmt{i}", email=f"fmt{i}@example.com", role=Role.MANAGER),
                    format="json",
                )
                self.assertEqual(resp.status_code, 201, resp.data)
                self.assertEqual(resp.data["phone"], "+919876543210")

    def test_invalid_numbers_are_still_rejected_on_create(self):
        for bad in ("98765", "abcdefghij", "+1 (415) 555-2671 ext 9"):
            with self.subTest(bad=bad):
                resp = self.client.post(reverse("user-list"), new_user_payload(phone=bad), format="json")
                self.assertEqual(resp.status_code, 400)

    def test_duplicate_number_in_another_spelling_is_rejected(self):
        make_user(Role.DRIVER, "first", phone="+919876543210")
        resp = self.client.post(reverse("user-list"), new_user_payload(phone="919876543210", username="x2", email="x2@e.com"), format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("phone", resp.data["error"]["details"])

    def test_updating_a_user_with_their_own_number_is_allowed(self):
        user = make_user(Role.DRIVER, "own", phone="+919876543210")
        resp = self.client.patch(reverse("user-detail", args=[user.pk]), {"phone": "9876543210"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)

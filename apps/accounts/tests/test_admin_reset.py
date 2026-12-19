"""One-time, environment-driven Admin password recovery (no shell needed). See reset_admin_password command."""
import io
import os
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from django.urls import reverse
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import AdminPasswordReset, User
from apps.core.constants import Role
from apps.core.testing import PASSWORD, make_user

TOKEN = "t0ken-" + "x" * 40  # test value only
NEW_PASSWORD = "Brand-New!Admin#2026"


def run(identifier="live_admin", token=TOKEN, password=NEW_PASSWORD):
    env = {k: v for k, v in {
        "ADMIN_RESET_USERNAME": identifier, "ADMIN_RESET_TOKEN": token, "ADMIN_RESET_NEW_PASSWORD": password,
    }.items() if v is not None}
    out = io.StringIO()
    with mock.patch.dict(os.environ, env, clear=False):
        call_command("reset_admin_password", stdout=out)
    return out.getvalue()


def clean_env():
    return mock.patch.dict(os.environ, {}, clear=False)


class AdminResetTests(TestCase):
    def setUp(self):
        cache.clear()
        for var in ("ADMIN_RESET_USERNAME", "ADMIN_RESET_TOKEN", "ADMIN_RESET_NEW_PASSWORD"):
            os.environ.pop(var, None)
        self.admin = make_user(Role.ADMIN, "live_admin")
        self.manager = make_user(Role.MANAGER, "mgr1")
        self.driver = make_user(Role.DRIVER, "drv1", phone="+919876543210")

    def password_hashes(self):
        return dict(User.objects.values_list("username", "password"))

    def test_resets_existing_admin_and_the_new_password_signs_in_on_the_web(self):
        run()
        client = Client()
        bad = client.post(reverse("web:login"), {"username": "live_admin", "password": PASSWORD})
        self.assertEqual(bad.status_code, 400)  # the old password no longer works
        ok = client.post(reverse("web:login"), {"username": "live_admin", "password": NEW_PASSWORD})
        self.assertEqual(ok.status_code, 302)
        by_email = Client().post(reverse("web:login"), {"username": self.admin.email.upper(), "password": NEW_PASSWORD})
        self.assertEqual(by_email.status_code, 302)

    def test_only_the_target_admin_row_changes(self):
        before = self.password_hashes()
        users_before = User.objects.count()
        run()
        after = self.password_hashes()
        self.assertNotEqual(before["live_admin"], after["live_admin"])
        for name in ("mgr1", "drv1"):
            self.assertEqual(before[name], after[name])
        self.assertEqual(User.objects.count(), users_before)

    def test_mobile_phone_login_is_unaffected(self):
        run()
        resp = self.client.post(
            reverse("auth-login"), {"phone": "9876543210", "password": PASSWORD, "role": "DRIVER"}, content_type="application/json"
        )
        self.assertEqual(resp.status_code, 200)

    def test_uses_set_password_so_existing_refresh_tokens_are_revoked(self):
        RefreshToken.for_user(self.admin)
        other = RefreshToken.for_user(self.manager)
        run()
        mine = OutstandingToken.objects.get(user=self.admin)
        self.assertTrue(BlacklistedToken.objects.filter(token=mine).exists())
        theirs = OutstandingToken.objects.get(user=self.manager)
        self.assertFalse(BlacklistedToken.objects.filter(token=theirs).exists())
        self.assertTrue(other)

    def test_token_is_single_use(self):
        run()
        hash_after_first = self.password_hashes()["live_admin"]
        with self.assertRaisesMessage(CommandError, "already been used"):
            run(password="Another!Pass#2026")
        self.assertEqual(self.password_hashes()["live_admin"], hash_after_first)
        self.assertEqual(AdminPasswordReset.objects.count(), 1)

    def test_a_fresh_token_allows_another_reset(self):
        run()
        run(token="second-" + "y" * 40, password="Second!Admin#2026")
        self.assertEqual(AdminPasswordReset.objects.count(), 2)
        ok = Client().post(reverse("web:login"), {"username": "live_admin", "password": "Second!Admin#2026"})
        self.assertEqual(ok.status_code, 302)

    def test_audit_row_stores_no_password_and_no_token(self):
        run()
        row = AdminPasswordReset.objects.get()
        self.assertEqual(row.username, "live_admin")
        blob = f"{row.token_fingerprint}{row.username}{row.user_id}"
        self.assertNotIn(TOKEN, blob)
        self.assertNotIn(NEW_PASSWORD, blob)
        self.assertEqual(len(row.token_fingerprint), 64)

    def test_refuses_non_admin_targets(self):
        for name in ("mgr1", "drv1"):
            before = self.password_hashes()
            with self.assertRaisesMessage(CommandError, "not an Admin account"):
                run(identifier=name)
            self.assertEqual(self.password_hashes(), before)
        self.assertEqual(AdminPasswordReset.objects.count(), 0)

    def test_refuses_unknown_and_inactive_accounts_and_never_creates_one(self):
        count = User.objects.count()
        with self.assertRaisesMessage(CommandError, "No account matches"):
            run(identifier="ghost")
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        with self.assertRaisesMessage(CommandError, "inactive"):
            run()
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_active)  # not reactivated
        self.assertEqual(User.objects.count(), count)

    def test_refuses_short_token_weak_password_and_half_configured_runs(self):
        before = self.password_hashes()
        with self.assertRaisesMessage(CommandError, "at least 32"):
            run(token="short")
        with self.assertRaisesMessage(CommandError, "rejected"):
            run(password="password")
        with self.assertRaisesMessage(CommandError, "BOTH"):
            run(password=None)
        with self.assertRaisesMessage(CommandError, "BOTH"):
            run(token=None)
        self.assertEqual(self.password_hashes(), before)
        self.assertEqual(AdminPasswordReset.objects.count(), 0)

    def test_does_nothing_unless_configured(self):
        before = self.password_hashes()
        out = io.StringIO()
        call_command("reset_admin_password", stdout=out)
        self.assertIn("nothing to do", out.getvalue())
        self.assertEqual(self.password_hashes(), before)

    def test_username_only_is_a_read_only_report_without_secrets(self):
        before = self.password_hashes()
        out = run(token=None, password=None)
        self.assertIn("role=ADMIN", out)
        self.assertIn("is_active=True", out)
        self.assertIn("hash_algorithm=", out)
        self.assertNotIn("hash_algorithm=UNRECOGNISED", out)
        self.assertNotIn(before["live_admin"], out)  # the stored hash itself is never printed
        self.assertNotIn("$", out)
        self.assertEqual(self.password_hashes(), before)

    def test_report_flags_an_unrecognised_hash(self):
        User.objects.filter(pk=self.admin.pk).update(password="not-a-django-hash")
        out = run(token=None, password=None)
        self.assertIn("hash_algorithm=UNRECOGNISED", out)

    def test_output_never_contains_the_password_or_the_token(self):
        out = run()
        self.assertNotIn(NEW_PASSWORD, out)
        self.assertNotIn(TOKEN, out)
        self.assertIn("now spent", out)

    def test_no_http_route_exposes_the_recovery(self):
        client = Client()
        for path in ("/reset-admin/", "/reset_admin_password/", "/api/v1/auth/reset-admin/", "/admin-reset/"):
            self.assertEqual(client.post(path, {"token": TOKEN, "password": NEW_PASSWORD}).status_code, 404)

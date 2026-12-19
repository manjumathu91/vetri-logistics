"""Failed web sign-ins are explained in the SERVER log only (never in the response, never with the password)."""
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from apps.core.constants import Role
from apps.core.testing import PASSWORD, make_user

GENERIC = "Incorrect username/email or password, or the account is not active."


class FailedLoginLogTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = make_user(Role.ADMIN, "live_admin")

    def attempt(self, username, password):
        with self.assertLogs("vetri.security", level="WARNING") as captured:
            resp = Client().post(reverse("web:login"), {"username": username, "password": password})
        self.assertEqual(resp.status_code, 400)
        self.assertIn(GENERIC, resp.content.decode())  # the browser still gets the same generic message
        return "\n".join(captured.output)

    def test_wrong_password_is_logged_without_the_password(self):
        log = self.attempt("live_admin", "Typed-Wrong#1234")
        self.assertIn("reason=password_mismatch", log)
        self.assertIn("live_admin", log)
        self.assertNotIn("Typed-Wrong#1234", log)

    def test_unknown_inactive_and_unusable_hash_reasons(self):
        self.assertIn("reason=no_such_user", self.attempt("ghost", PASSWORD))
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        self.assertIn("reason=inactive_account", self.attempt("live_admin", PASSWORD))
        self.admin.is_active = True
        self.admin.set_unusable_password()
        self.admin.save()
        self.assertIn("reason=unusable_password_hash", self.attempt("live_admin", PASSWORD))

    def test_email_login_failure_resolves_the_account(self):
        self.assertIn("reason=password_mismatch", self.attempt(self.admin.email, "Nope!Nope#2026"))

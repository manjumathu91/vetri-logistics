
import io
import os
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.accounts.models import AdminCreationRecord
from apps.core.constants import Role
from apps.core.testing import make_user

User = get_user_model()

TOKEN = "create-admin-" + "x" * 40
PASSWORD = "Strong!Admin#2026"


def run(username="live_admin", email="admin1@gmail.com",
        token=TOKEN, password=PASSWORD):
    values = {
        "CREATE_ADMIN_USERNAME": username,
        "CREATE_ADMIN_EMAIL": email,
        "CREATE_ADMIN_TOKEN": token,
        "CREATE_ADMIN_PASSWORD": password,
    }
    env = {key: value for key, value in values.items() if value is not None}
    output = io.StringIO()

    with mock.patch.dict(os.environ, env, clear=False):
        call_command("create_admin", stdout=output)

    return output.getvalue()


class CreateAdminTests(TestCase):

    def setUp(self):
        for key in (
            "CREATE_ADMIN_USERNAME",
            "CREATE_ADMIN_EMAIL",
            "CREATE_ADMIN_TOKEN",
            "CREATE_ADMIN_PASSWORD",
        ):
            os.environ.pop(key, None)

    def test_creates_one_admin_successfully(self):
        output = run()

        admin = User.objects.get(username="live_admin")

        self.assertEqual(admin.email, "admin1@gmail.com")
        self.assertEqual(admin.role, Role.ADMIN)
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)
        self.assertTrue(admin.is_active)
        self.assertTrue(admin.check_password(PASSWORD))
        self.assertEqual(AdminCreationRecord.objects.count(), 1)
        self.assertNotIn(PASSWORD, output)
        self.assertNotIn(TOKEN, output)


    def test_creation_token_can_only_be_used_once(self):
        run()
        output = run()

        self.assertIn("Admin creation already completed", output)
        self.assertEqual(User.objects.filter(role=Role.ADMIN).count(), 1)
        self.assertEqual(AdminCreationRecord.objects.count(), 1)

    
    def test_refuses_creation_when_admin_already_exists(self):
        make_user(Role.ADMIN, "existing_admin")

        output = run()

        self.assertIn("An Admin already exists", output)
        self.assertFalse(User.objects.filter(username="live_admin").exists())
        self.assertEqual(AdminCreationRecord.objects.count(), 0)

    def test_refuses_duplicate_username(self):
        make_user(Role.MANAGER, "live_admin")

        with self.assertRaisesMessage(CommandError, "Username already exists"):
            run()

        self.assertEqual(AdminCreationRecord.objects.count(), 0)

    def test_refuses_duplicate_email(self):
        make_user(Role.MANAGER, "manager1")
        User.objects.filter(username="manager1").update(
            email="admin1@gmail.com"
        )

        with self.assertRaisesMessage(CommandError, "Email already exists"):
            run()

        self.assertEqual(AdminCreationRecord.objects.count(), 0)

    def test_refuses_short_authorization_token(self):
        with self.assertRaisesMessage(CommandError, "at least 32"):
            run(token="short")

        self.assertFalse(User.objects.filter(username="live_admin").exists())

    def test_refuses_missing_configuration(self):
        with self.assertRaisesMessage(CommandError, "All CREATE_ADMIN_*"):
            run(password=None)

        self.assertFalse(User.objects.filter(username="live_admin").exists())
        self.assertEqual(AdminCreationRecord.objects.count(), 0)

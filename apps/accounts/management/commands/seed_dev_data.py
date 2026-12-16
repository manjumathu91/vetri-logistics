"""Development seed data. Creates one user per role (plus a second supervisor and driver).

Usage:  python manage.py seed_dev_data [--reset-passwords] [--force]
The shared dev password comes from SEED_DEFAULT_PASSWORD (env) and is for DEVELOPMENT ONLY.
"""
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.core.constants import Role

DEFAULT_DEV_PASSWORD = "ChangeMe@12345"

SEED_USERS = [
    ("admin1", "admin1@vetri.example.com", Role.ADMIN, "Asha", "Admin", "+919000000001"),
    ("manager1", "manager1@vetri.example.com", Role.MANAGER, "Mani", "Manager", "+919000000002"),
    ("supervisor1", "supervisor1@vetri.example.com", Role.SUPERVISOR, "Suresh", "Supervisor", "+919000000003"),
    ("supervisor2", "supervisor2@vetri.example.com", Role.SUPERVISOR, "Sathya", "Supervisor", "+919000000004"),
    ("driver1", "driver1@vetri.example.com", Role.DRIVER, "Dinesh", "Driver", "+919000000005"),
    ("driver2", "driver2@vetri.example.com", Role.DRIVER, "Dhanush", "Driver", "+919000000006"),
]


class Command(BaseCommand):
    help = "Create development users for all four roles (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--reset-passwords", action="store_true",
                            help="Reset password of existing seed users to the dev password.")
        parser.add_argument("--force", action="store_true",
                            help="Allow running when DEBUG is False.")

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError("Refusing to seed demo users while DEBUG is False. Use --force to override.")

        password = os.environ.get("SEED_DEFAULT_PASSWORD", DEFAULT_DEV_PASSWORD)
        for username, email, role, first, last, phone in SEED_USERS:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"email": email, "role": role, "first_name": first,
                          "last_name": last, "phone": phone},
            )
            if created or options["reset_passwords"]:
                user.set_password(password)
                user.save(update_fields=["password"])
            self.stdout.write(f"{'created' if created else 'exists '}  {username:<12} {role}")

        self.stdout.write(self.style.SUCCESS(
            "Seed complete. Development login password is the value of SEED_DEFAULT_PASSWORD "
            f"(default: {DEFAULT_DEV_PASSWORD}). Never use these accounts in production."
        ))

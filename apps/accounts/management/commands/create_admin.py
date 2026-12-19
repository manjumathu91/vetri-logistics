

import hashlib
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction

from apps.accounts.models import AdminCreationRecord
from apps.core.constants import Role

User = get_user_model()


class Command(BaseCommand):
    help = "Create exactly one environment-authorized Admin account."

    def handle(self, *args, **options):
        username = os.environ.get("CREATE_ADMIN_USERNAME", "").strip()
        email = os.environ.get("CREATE_ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("CREATE_ADMIN_PASSWORD", "")
        token = os.environ.get("CREATE_ADMIN_TOKEN", "")

        values = (username, email, password, token)

        # Safe no-op when the optional creation configuration is absent.
        if not any(values):
            self.stdout.write("Admin creation: nothing to do.")
            return

        if not all(values):
            raise CommandError("All CREATE_ADMIN_* variables are required.")

        if len(token) < 32:
            raise CommandError(
                "Authorization token must be at least 32 characters."
            )

        try:
            validate_email(email)
            validate_password(password)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages))

        fingerprint = hashlib.sha256(token.encode("utf-8")).hexdigest()

        try:
            with transaction.atomic():

                # Never create another Admin after the one-time operation.
                if AdminCreationRecord.objects.exists():
                    self.stdout.write(
                        "Admin creation already completed. No changes made."
                    )
                    return

                # Existing Admin means no creation is necessary.
                if User.objects.filter(role=Role.ADMIN).exists():
                    self.stdout.write(
                        "An Admin already exists. No changes made."
                    )
                    return

                if AdminCreationRecord.objects.filter(
                    token_fingerprint=fingerprint
                ).exists():
                    raise CommandError(
                        "This creation token has already been used."
                    )

                if User.objects.filter(username=username).exists():
                    raise CommandError(
                        "Username already exists. No account created."
                    )

                if User.objects.filter(email__iexact=email).exists():
                    raise CommandError(
                        "Email already exists. No account created."
                    )

                user = User(
                    username=username,
                    email=email,
                    role=Role.ADMIN,
                    is_staff=True,
                    is_superuser=True,
                    is_active=True,
                )
                user.set_password(password)
                user.full_clean()
                user.save()

                AdminCreationRecord.objects.create(
                    token_fingerprint=fingerprint,
                    user=user,
                    username=username,
                )

        except IntegrityError:
            raise CommandError("Database conflict. No Admin created.")

        self.stdout.write(
            self.style.SUCCESS(
                f"Admin '{username}' created successfully. "
                "Remove all CREATE_ADMIN_* environment variables immediately."
            )
        )

from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.core.validators import RegexValidator
from django.db import models

from apps.core.constants import Role

phone_validator = RegexValidator(
    regex=r"^\+?\d{10,15}$",
    message="Enter a valid phone number: 10-15 digits, optional leading +.",
)


class UserManager(DjangoUserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("role", Role.ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)


class CustomRole(models.Model):
    """A job title the Admin can add from the dashboard (e.g. "Accountant", "Dispatcher").

    It does not invent new permissions: every custom role is built on one of the four base roles and gets exactly
    that role's access. That keeps every existing permission check, notification rule and mobile/web login unchanged."""

    name = models.CharField(max_length=60, unique=True)
    base_role = models.CharField(max_length=20, choices=Role.choices)
    description = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} (based on {self.base_role})"


class User(AbstractUser):
    """Single user table for all four roles (Admin, Manager, Supervisor, Driver)."""

    email = models.EmailField("email address", unique=True)
    phone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    role = models.CharField(max_length=20, choices=Role.choices, db_index=True)
    custom_role = models.ForeignKey(CustomRole, null=True, blank=True, on_delete=models.PROTECT, related_name="users")

    objects = UserManager()

    REQUIRED_FIELDS = ["email"]

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.username} ({self.role})"

    @property
    def is_admin_role(self):
        return self.role == Role.ADMIN

    @property
    def is_manager_role(self):
        return self.role == Role.MANAGER

    @property
    def is_supervisor_role(self):
        return self.role == Role.SUPERVISOR

    @property
    def is_driver_role(self):
        return self.role == Role.DRIVER

"""Shared test helpers (reused by every phase's tests)."""
from django.urls import reverse

from apps.accounts.models import User

PASSWORD = "Str0ng!Pass#2026"


def make_user(role, username=None, **extra):
    username = username or f"{role.lower()}_{User.objects.count() + 1}"
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password=PASSWORD,
        role=role,
        **extra,
    )


class AuthMixin:
    """Mixin for APITestCase: login helpers."""

    def login(self, user, password=PASSWORD):
        return self.client.post(
            reverse("auth-login"), {"username": user.username, "password": password}, format="json"
        )

    def auth(self, user):
        """Log in and attach the bearer token to the test client. Returns token dict."""
        resp = self.login(user)
        assert resp.status_code == 200, resp.data
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        return resp.data

    def logout_client(self):
        self.client.credentials()


def make_driver(code="DRV001", username=None, license_expiry=None, **extra):
    """Create a DRIVER user plus DriverProfile (lazy imports avoid app-loading cycles)."""
    from datetime import timedelta

    from django.utils import timezone

    from apps.core.constants import Role
    from apps.drivers.models import DriverProfile

    user = make_user(Role.DRIVER, username or f"driver_{code.lower()}")
    return DriverProfile.objects.create(
        user=user,
        employee_code=code,
        license_number=f"TN{code}LIC",
        license_type="HMV",
        license_expiry=license_expiry or timezone.localdate() + timedelta(days=365),
        **extra,
    )


def make_vehicle(registration="TN01AB1234", **extra):
    from apps.vehicles.models import Vehicle

    return Vehicle.objects.create(registration_number=registration, vehicle_type="TRUCK", **extra)


def make_mechanic(name="Murugan Garage", **extra):
    from apps.mechanics.models import Mechanic

    return Mechanic.objects.create(name=name, phone="+919876512345", **extra)

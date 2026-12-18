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


def make_inspection(vehicle, days_ago=0, status="PASSED", inspector=None):
    """A vehicle inspection recorded `days_ago` days ago (default: a passed one today)."""
    from datetime import timedelta

    from django.utils import timezone

    from apps.inspections.models import VehicleInspection

    if inspector is None:
        from apps.core.constants import Role as _Role

        inspector = User.objects.order_by("id").first() or make_user(_Role.ADMIN, "test-inspector")
    return VehicleInspection.objects.create(
        vehicle=vehicle, inspected_on=timezone.localdate() - timedelta(days=days_ago), engine="GOOD", tyres="GOOD",
        brakes="GOOD", lights="GOOD", general="GOOD", status=status, inspector=inspector,
    )


def make_vehicle(registration="TN01AB1234", inspected=False, **extra):
    from apps.vehicles.models import Vehicle

    vehicle = Vehicle.objects.create(registration_number=registration, vehicle_type="TRUCK", **extra)
    if inspected:  # tests of the trip workflow need a vehicle that already has a valid passed inspection
        make_inspection(vehicle)
    return vehicle


def make_mechanic(name="Murugan Garage", **extra):
    from apps.mechanics.models import Mechanic

    return Mechanic.objects.create(name=name, phone="+919876512345", **extra)

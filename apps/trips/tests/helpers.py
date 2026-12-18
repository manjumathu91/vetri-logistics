import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.constants import Role
from apps.core.testing import AuthMixin, make_driver, make_user, make_vehicle
from apps.trips.models import Trip

TEMP_MEDIA = tempfile.mkdtemp(prefix="vetri_trip_media_")


def future(days=2, hours=0):
    return timezone.now() + timedelta(days=days, hours=hours)


def pdf(name="d.pdf"):
    return SimpleUploadedFile(name, b"%PDF-1.4 x", content_type="application/pdf")


@override_settings(
    NOTIFICATION_MODE="mock", TRIP_REQUIRED_DRIVER_DOCS=[], TRIP_REQUIRED_VEHICLE_DOCS=[],
    MEDIA_ROOT=TEMP_MEDIA,
)
class TripBase(AuthMixin, APITestCase):
    """Builds every role and drives the whole workflow through the real API."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = make_user(Role.ADMIN, "adm")
        self.manager = make_user(Role.MANAGER, "mgr")
        self.manager2 = make_user(Role.MANAGER, "mgr2")
        self.supervisor = make_user(Role.SUPERVISOR, "sup")
        self.supervisor2 = make_user(Role.SUPERVISOR, "sup2")
        self.driver = make_driver("T1")
        self.driver2 = make_driver("T2")
        self.vehicle = make_vehicle("TN40TR0001", inspected=True, capacity_tons=Decimal("10.00"))
        self.vehicle2 = make_vehicle("TN40TR0002", inspected=True, capacity_tons=Decimal("10.00"))

    # ---- request helpers
    def call(self, user, name, trip=None, data=None, method="post", expect=None):
        self.auth(user)
        args = [trip.pk if hasattr(trip, "pk") else trip] if trip is not None else []
        resp = getattr(self.client, method)(reverse(name, args=args), data or {}, format="json")
        if expect is not None:
            self.assertEqual(resp.status_code, expect, getattr(resp, "data", resp))
        return resp

    def payload(self, **over):
        data = {
            "origin": "Chennai", "destination": "Bengaluru", "scheduled_start": future().isoformat(),
            "cargo_description": "Steel coils", "cargo_weight_tons": "8.00",
            "customer_name": "ACME Steels", "vehicle": self.vehicle.pk,
        }
        data.update(over)
        return data

    def refresh(self, trip):
        return Trip.objects.get(pk=trip.pk)

    # ---- workflow steps (each asserts success)
    def make_trip(self, **over):
        resp = self.call(self.manager, "trip-list", data=self.payload(**over), expect=201)
        return Trip.objects.get(pk=resp.data["id"])

    def to_supervisor(self, trip=None, supervisor=None, **over):
        trip = trip or self.make_trip(**over)
        self.call(self.manager, "trip-assign-supervisor", trip, {"supervisor": (supervisor or self.supervisor).pk}, expect=200)
        return self.refresh(trip)

    def verified(self, trip=None, driver=None, **over):
        trip = self.refresh(trip) if trip else self.to_supervisor(**over)
        sup = trip.supervisor
        self.call(sup, "trip-assign-driver", trip, {"driver": (driver or self.driver).pk}, expect=200)
        self.call(sup, "trip-verify", trip, {"trip_details_ok": True, "driver_ok": True,
                                             "vehicle_ok": True, "documents_ok": True, "inspection_ok": True}, expect=201)
        return self.refresh(trip)

    def submitted(self, trip=None, **kw):
        trip = self.refresh(trip) if trip else self.verified(**kw)
        self.call(trip.supervisor, "trip-submit-to-manager", trip, expect=200)
        return self.refresh(trip)

    def manager_approved(self, trip=None, **kw):
        trip = trip or self.submitted(**kw)
        self.call(self.manager, "trip-manager-approve", trip, expect=200)
        return self.refresh(trip)

    def admin_approved(self, trip=None, **kw):
        trip = trip or self.manager_approved(**kw)
        self.call(self.admin, "trip-admin-approve", trip, expect=200)
        return self.refresh(trip)

    def started(self, trip=None, km=1000, **kw):
        trip = self.refresh(trip) if trip else self.admin_approved(**kw)
        self.call(trip.driver.user, "trip-start", trip, {"start_odometer_km": km}, expect=200)
        return self.refresh(trip)

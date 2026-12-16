from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel

EXPIRY_FIELDS = ("insurance_expiry", "fitness_expiry", "permit_expiry", "pollution_expiry")


class Vehicle(TimeStampedModel):
    class VehicleType(models.TextChoices):
        TRUCK = "TRUCK", "Truck"
        MINI_TRUCK = "MINI_TRUCK", "Mini truck"
        TRAILER = "TRAILER", "Trailer"
        TANKER = "TANKER", "Tanker"
        CONTAINER = "CONTAINER", "Container"
        VAN = "VAN", "Van"
        OTHER = "OTHER", "Other"

    class FuelType(models.TextChoices):
        DIESEL = "DIESEL", "Diesel"
        PETROL = "PETROL", "Petrol"
        CNG = "CNG", "CNG"
        ELECTRIC = "ELECTRIC", "Electric"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        UNDER_MAINTENANCE = "UNDER_MAINTENANCE", "Under maintenance"
        INACTIVE = "INACTIVE", "Inactive"

    registration_number = models.CharField(max_length=15, unique=True)
    vehicle_type = models.CharField(max_length=15, choices=VehicleType.choices)
    make = models.CharField(max_length=60, blank=True)
    model = models.CharField(max_length=60, blank=True)
    year_of_manufacture = models.PositiveSmallIntegerField(null=True, blank=True)
    capacity_tons = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    fuel_type = models.CharField(max_length=10, choices=FuelType.choices, default=FuelType.DIESEL)
    chassis_number = models.CharField(max_length=40, blank=True)
    engine_number = models.CharField(max_length=40, blank=True)
    current_odometer_km = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    insurance_expiry = models.DateField(null=True, blank=True)
    fitness_expiry = models.DateField(null=True, blank=True)
    permit_expiry = models.DateField(null=True, blank=True)
    pollution_expiry = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["registration_number"]

    def __str__(self):
        return self.registration_number

    def compliance_alerts(self, within_days=30):
        """Expired or soon-to-expire compliance dates: list of dicts."""
        today = timezone.localdate()
        limit = today + timedelta(days=within_days)
        alerts = []
        for field in EXPIRY_FIELDS:
            value = getattr(self, field)
            if value is None or value > limit:
                continue
            alerts.append({
                "field": field,
                "expiry_date": value,
                "days_left": (value - today).days,
                "status": "EXPIRED" if value < today else "EXPIRING_SOON",
            })
        return alerts

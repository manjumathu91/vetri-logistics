import re
from datetime import date

from rest_framework import serializers

from .models import EXPIRY_FIELDS, Vehicle

EDITABLE_FIELDS = [
    "registration_number", "vehicle_type", "make", "model", "year_of_manufacture",
    "capacity_tons", "fuel_type", "chassis_number", "engine_number", "current_odometer_km",
    "status", *EXPIRY_FIELDS,
]


class VehicleSerializer(serializers.ModelSerializer):
    compliance_alerts = serializers.SerializerMethodField()

    class Meta:
        model = Vehicle
        fields = ["id", *EDITABLE_FIELDS, "compliance_alerts", "created_at", "updated_at"]
        read_only_fields = ["id", "compliance_alerts", "created_at", "updated_at"]
        extra_kwargs = {"registration_number": {"validators": []}}

    def get_compliance_alerts(self, obj) -> list:
        return obj.compliance_alerts()

    def validate_registration_number(self, value):
        value = re.sub(r"[\s-]", "", value).upper()
        if not re.fullmatch(r"[A-Z0-9]{6,15}", value):
            raise serializers.ValidationError(
                "Registration number must be 6-15 letters/digits (spaces and hyphens are ignored)."
            )
        qs = Vehicle.objects.filter(registration_number=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A vehicle with this registration number already exists.")
        return value

    def validate_year_of_manufacture(self, value):
        if value is not None and not (1980 <= value <= date.today().year + 1):
            raise serializers.ValidationError(f"Year must be between 1980 and {date.today().year + 1}.")
        return value

    def validate_capacity_tons(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError("Capacity must be greater than zero.")
        return value

    def validate_current_odometer_km(self, value):
        if self.instance and value < self.instance.current_odometer_km:
            raise serializers.ValidationError(
                f"Odometer cannot be reduced (current reading is {self.instance.current_odometer_km} km)."
            )
        return value

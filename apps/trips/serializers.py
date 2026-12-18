from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import User
from apps.core.constants import Role
from apps.drivers.models import DriverProfile
from apps.vehicles.models import Vehicle

from . import services
from .constants import CargoCondition
from .models import Trip, TripApprovalHistory, TripCompletionReport, TripCompletionVerification, TripVerification

WRITE_FIELDS = [
    "origin", "destination", "scheduled_start", "scheduled_end", "cargo_description",
    "cargo_weight_tons", "customer_name", "customer_phone", "distance_km", "remarks", "vehicle",
]


def _person(user):
    return (user.get_full_name() or user.username) if user else None


class TripVerificationSerializer(serializers.ModelSerializer):
    is_passed = serializers.BooleanField(read_only=True)
    verified_by_name = serializers.SerializerMethodField()

    class Meta:
        model = TripVerification
        fields = ["id", "round_no", "verified_by", "verified_by_name", "trip_details_ok", "driver_ok",
                  "vehicle_ok", "documents_ok", "inspection_ok", "is_passed", "is_current", "remarks", "system_checks",
                  "created_at"]
        read_only_fields = fields

    def get_verified_by_name(self, obj) -> str:
        return _person(obj.verified_by)


class TripCompletionVerificationSerializer(serializers.ModelSerializer):
    is_passed = serializers.BooleanField(read_only=True)
    verified_by_name = serializers.SerializerMethodField()

    class Meta:
        model = TripCompletionVerification
        fields = ["id", "completion_round", "verified_by", "verified_by_name", "information_ok", "cargo_ok",
                  "attachments_ok", "is_passed", "is_current", "remarks", "created_at"]
        read_only_fields = fields

    def get_verified_by_name(self, obj) -> str:
        return _person(obj.verified_by)


class TripHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    actor_role = serializers.CharField(source="actor.role", read_only=True, default=None)

    class Meta:
        model = TripApprovalHistory
        fields = ["id", "round_no", "stage", "action", "from_status", "to_status", "actor",
                  "actor_name", "actor_role", "reason", "created_at"]
        read_only_fields = fields

    def get_actor_name(self, obj) -> str | None:
        return _person(obj.actor)


class TripListSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    next_action_by = serializers.CharField(read_only=True)
    can_start = serializers.BooleanField(read_only=True)
    distance_travelled_km = serializers.IntegerField(read_only=True)
    vehicle_registration = serializers.CharField(source="vehicle.registration_number", read_only=True)
    driver_name = serializers.SerializerMethodField()
    driver_employee_code = serializers.CharField(source="driver.employee_code", read_only=True, default=None)
    driver_phone = serializers.CharField(source="driver.user.phone", read_only=True, default=None)
    supervisor_name = serializers.SerializerMethodField()
    supervisor_phone = serializers.CharField(source="supervisor.phone", read_only=True, default=None)
    created_by_name = serializers.SerializerMethodField()
    created_by_phone = serializers.CharField(source="created_by.phone", read_only=True, default=None)
    vehicle_odometer_km = serializers.IntegerField(source="vehicle.current_odometer_km", read_only=True)

    class Meta:
        model = Trip
        fields = [
            "id", "trip_no", "status", "status_display", "next_action_by", "can_start", "round_no", "completion_round",
            *WRITE_FIELDS, "vehicle_registration", "driver", "driver_name", "driver_employee_code",
            "supervisor", "supervisor_name", "created_by", "created_by_name",
            "driver_phone", "supervisor_phone", "created_by_phone", "vehicle_odometer_km",
            "supervisor_assigned_at", "submitted_at", "manager_decided_at", "admin_decided_at",
            "start_odometer_km", "actual_start", "end_odometer_km", "actual_end", "completed_at",
            "distance_travelled_km", "closed_at", "created_at", "updated_at",
        ]
        read_only_fields = fields

    def get_driver_name(self, obj) -> str | None:
        return _person(obj.driver.user) if obj.driver_id else None

    def get_supervisor_name(self, obj) -> str | None:
        return _person(obj.supervisor)

    def get_created_by_name(self, obj) -> str:
        return _person(obj.created_by)


class TripDetailSerializer(TripListSerializer):
    current_verification = serializers.SerializerMethodField()
    current_completion_verification = serializers.SerializerMethodField()

    class Meta(TripListSerializer.Meta):
        fields = TripListSerializer.Meta.fields + ["current_verification", "current_completion_verification"]
        read_only_fields = fields

    def get_current_verification(self, obj):
        verification = obj.verifications.filter(is_current=True).select_related("verified_by").first()
        return TripVerificationSerializer(verification).data if verification else None

    def get_current_completion_verification(self, obj):
        verification = obj.completion_verifications.filter(is_current=True).select_related("verified_by").first()
        return TripCompletionVerificationSerializer(verification).data if verification else None


# ----------------------------------------------------------------- write serializers
class TripWriteSerializer(serializers.ModelSerializer):
    vehicle = serializers.PrimaryKeyRelatedField(queryset=Vehicle.objects.all())

    class Meta:
        model = Trip
        fields = WRITE_FIELDS

    def validate_vehicle(self, value):
        if value.status != Vehicle.Status.ACTIVE:
            raise serializers.ValidationError(
                f"Vehicle {value.registration_number} is not available (status {value.get_status_display()})."
            )
        return value

    def validate_cargo_weight_tons(self, value):
        if value is not None and value <= Decimal("0"):
            raise serializers.ValidationError("Cargo weight must be greater than zero.")
        return value

    def validate_origin(self, value):
        if not value.strip():
            raise serializers.ValidationError("This field may not be blank.")
        return value.strip()

    validate_destination = validate_origin

    def _merged(self, attrs, name):
        if name in attrs:
            return attrs[name]
        return getattr(self.instance, name, None) if self.instance else None

    def validate(self, attrs):
        start = self._merged(attrs, "scheduled_start")
        end = self._merged(attrs, "scheduled_end")
        if start and end and end <= start:
            raise serializers.ValidationError({"scheduled_end": "Must be after the scheduled start."})
        if self.instance is None and start and start < timezone.now() - timedelta(hours=1):
            raise serializers.ValidationError({"scheduled_start": "Cannot be in the past."})
        vehicle = self._merged(attrs, "vehicle")
        weight = self._merged(attrs, "cargo_weight_tons")
        if vehicle and weight and vehicle.capacity_tons and weight > vehicle.capacity_tons:
            raise serializers.ValidationError(
                {"cargo_weight_tons": f"Exceeds the vehicle capacity of {vehicle.capacity_tons} t."}
            )
        return attrs


class TripCreateSerializer(TripWriteSerializer):
    supervisor = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(role=Role.SUPERVISOR, is_active=True), required=False
    )

    class Meta(TripWriteSerializer.Meta):
        fields = WRITE_FIELDS + ["supervisor"]

    def create(self, validated_data):
        return services.create_trip(actor=self.context["request"].user, **validated_data)


class TripUpdateSerializer(TripWriteSerializer):
    def update(self, instance, validated_data):
        return services.update_trip(instance, actor=self.context["request"].user, **validated_data)


class AssignSupervisorSerializer(serializers.Serializer):
    supervisor = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(role=Role.SUPERVISOR, is_active=True)
    )


class AssignDriverSerializer(serializers.Serializer):
    driver = serializers.PrimaryKeyRelatedField(queryset=DriverProfile.objects.select_related("user"))


class VerifyTripSerializer(serializers.Serializer):
    trip_details_ok = serializers.BooleanField()
    driver_ok = serializers.BooleanField()
    vehicle_ok = serializers.BooleanField()
    documents_ok = serializers.BooleanField()
    inspection_ok = serializers.BooleanField(default=False)  # mandatory vehicle inspection
    remarks = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class VerifyCompletionSerializer(serializers.Serializer):
    information_ok = serializers.BooleanField()
    cargo_ok = serializers.BooleanField()
    attachments_ok = serializers.BooleanField()
    remarks = serializers.CharField(required=False, allow_blank=True, max_length=2000)


class RemarksSerializer(serializers.Serializer):
    remarks = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=1000)


class StartTripSerializer(serializers.Serializer):
    start_odometer_km = serializers.IntegerField(min_value=0)


class EndTripSerializer(serializers.Serializer):
    end_odometer_km = serializers.IntegerField(min_value=0)


class CompleteTripSerializer(serializers.Serializer):
    summary = serializers.CharField(max_length=3000)
    cargo_condition = serializers.ChoiceField(choices=CargoCondition.choices)
    receiver_name = serializers.CharField(max_length=150)
    receiver_phone = serializers.RegexField(
        r"^\+?\d{10,15}$", required=False, allow_blank=True, default="",
        error_messages={"invalid": "Enter a valid phone number: 10-15 digits, optional leading +."},
    )
    delivered_at = serializers.DateTimeField(required=False)
    delivery_notes = serializers.CharField(required=False, allow_blank=True, max_length=3000, default="")
    delay_reason = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class CompletionReportSerializer(serializers.ModelSerializer):
    trip_no = serializers.CharField(source="trip.trip_no", read_only=True)
    origin = serializers.CharField(source="trip.origin", read_only=True)
    destination = serializers.CharField(source="trip.destination", read_only=True)
    vehicle_registration = serializers.CharField(source="trip.vehicle.registration_number", read_only=True)
    driver_name = serializers.SerializerMethodField()
    submitted_by_name = serializers.SerializerMethodField()
    scheduled_start = serializers.DateTimeField(source="trip.scheduled_start", read_only=True)
    scheduled_end = serializers.DateTimeField(source="trip.scheduled_end", read_only=True)
    actual_start = serializers.DateTimeField(source="trip.actual_start", read_only=True)
    actual_end = serializers.DateTimeField(source="trip.actual_end", read_only=True)
    completed_at = serializers.DateTimeField(source="trip.completed_at", read_only=True)
    start_odometer_km = serializers.IntegerField(source="trip.start_odometer_km", read_only=True)
    end_odometer_km = serializers.IntegerField(source="trip.end_odometer_km", read_only=True)
    distance_travelled_km = serializers.IntegerField(source="trip.distance_travelled_km", read_only=True)
    duration_hours = serializers.SerializerMethodField()
    hours_late = serializers.SerializerMethodField()
    updates_count = serializers.SerializerMethodField()
    mechanical_issues_count = serializers.SerializerMethodField()
    mechanical_expenses = serializers.SerializerMethodField()

    class Meta:
        model = TripCompletionReport
        fields = [
            "id", "trip", "trip_no", "origin", "destination", "vehicle_registration", "driver_name",
            "submitted_by", "submitted_by_name", "scheduled_start", "scheduled_end", "actual_start",
            "actual_end", "completed_at", "delivered_at", "start_odometer_km", "end_odometer_km",
            "distance_travelled_km", "duration_hours", "hours_late", "cargo_condition", "receiver_name",
            "receiver_phone", "summary", "delivery_notes", "delay_reason", "updates_count",
            "mechanical_issues_count", "mechanical_expenses", "created_at",
        ]
        read_only_fields = fields

    def get_driver_name(self, obj) -> str | None:
        return _person(obj.trip.driver.user) if obj.trip.driver_id else None

    def get_submitted_by_name(self, obj) -> str:
        return _person(obj.submitted_by)

    def get_duration_hours(self, obj) -> float | None:
        trip = obj.trip
        if not (trip.actual_start and trip.actual_end):
            return None
        return round((trip.actual_end - trip.actual_start).total_seconds() / 3600, 2)

    def get_hours_late(self, obj) -> float | None:
        """Positive = arrived after the scheduled end, negative = early. Null without a scheduled end."""
        trip = obj.trip
        if not (trip.scheduled_end and trip.actual_end):
            return None
        return round((trip.actual_end - trip.scheduled_end).total_seconds() / 3600, 2)

    def get_updates_count(self, obj) -> int:
        return obj.trip.updates.count()

    def get_mechanical_issues_count(self, obj) -> int:
        return obj.trip.mechanical_issues.count()

    def get_mechanical_expenses(self, obj) -> dict:
        """Count and total per status (Pending / Approved / Rejected) at the time of reading."""
        from django.db.models import Count, Sum

        result = {status: {"count": 0, "total": "0.00"} for status in ("PENDING", "APPROVED", "REJECTED")}
        rows = obj.trip.mechanical_expenses.order_by().values("status").annotate(count=Count("id"), total=Sum("amount"))
        for row in rows:
            result[row["status"]] = {"count": row["count"], "total": f"{row['total']:.2f}"}
        return result

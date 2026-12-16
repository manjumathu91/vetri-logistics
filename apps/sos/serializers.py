from rest_framework import serializers

from apps.trips.access import trips_visible_to
from apps.trips.models import Trip

from .models import STAFF_ACTION_TYPES, SOSAction, SOSAlert

ADVISORY = (
    "This is an internal company alert: your Manager, Supervisor and Admin have been notified. "
    "The system does NOT contact the police or any emergency service. If anyone is in danger, "
    "call the emergency services yourself."
)


def _person(user):
    return (user.get_full_name() or user.username) if user else None


def _minutes(start, end):
    return round((end - start).total_seconds() / 60, 1) if start and end else None


class SOSActionSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    actor_role = serializers.CharField(source="actor.role", read_only=True, default=None)
    action_type_display = serializers.CharField(source="get_action_type_display", read_only=True)

    class Meta:
        model = SOSAction
        fields = ["id", "action_type", "action_type_display", "description", "actor", "actor_name",
                  "actor_role", "created_at"]
        read_only_fields = fields

    def get_actor_name(self, obj) -> str | None:
        return _person(obj.actor)


class SOSAlertSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(source="get_category_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    raised_by_name = serializers.SerializerMethodField()
    driver_employee_code = serializers.CharField(source="driver.employee_code", read_only=True, default=None)
    driver_phone = serializers.CharField(source="raised_by.phone", read_only=True)
    trip_no = serializers.CharField(source="trip.trip_no", read_only=True, default=None)
    trip_status = serializers.CharField(source="trip.status", read_only=True, default=None)
    trip_origin = serializers.CharField(source="trip.origin", read_only=True, default=None)
    trip_destination = serializers.CharField(source="trip.destination", read_only=True, default=None)
    vehicle_registration = serializers.CharField(source="trip.vehicle.registration_number", read_only=True, default=None)
    supervisor = serializers.IntegerField(source="trip.supervisor_id", read_only=True, default=None)
    supervisor_name = serializers.SerializerMethodField()
    acknowledged_by_name = serializers.SerializerMethodField()
    resolved_by_name = serializers.SerializerMethodField()
    raised_at = serializers.DateTimeField(source="created_at", read_only=True)
    minutes_to_acknowledge = serializers.SerializerMethodField()
    minutes_to_resolve = serializers.SerializerMethodField()
    actions_count = serializers.SerializerMethodField()

    class Meta:
        model = SOSAlert
        fields = [
            "id", "category", "category_display", "description", "location_text", "contact_phone",
            "status", "status_display", "raised_by", "raised_by_name", "driver", "driver_employee_code",
            "driver_phone", "trip", "trip_no", "trip_status", "trip_origin", "trip_destination",
            "vehicle_registration", "supervisor", "supervisor_name", "raised_at", "acknowledged_by",
            "acknowledged_by_name", "acknowledged_at", "resolved_by", "resolved_by_name", "resolved_at",
            "resolution_summary", "minutes_to_acknowledge", "minutes_to_resolve", "reminder_count",
            "actions_count", "updated_at",
        ]
        read_only_fields = fields

    def get_raised_by_name(self, obj) -> str:
        return _person(obj.raised_by)

    def get_supervisor_name(self, obj) -> str | None:
        return _person(obj.trip.supervisor) if obj.trip_id else None

    def get_acknowledged_by_name(self, obj) -> str | None:
        return _person(obj.acknowledged_by)

    def get_resolved_by_name(self, obj) -> str | None:
        return _person(obj.resolved_by)

    def get_minutes_to_acknowledge(self, obj) -> float | None:
        return _minutes(obj.created_at, obj.acknowledged_at)

    def get_minutes_to_resolve(self, obj) -> float | None:
        return _minutes(obj.created_at, obj.resolved_at)

    def get_actions_count(self, obj) -> int:
        return obj.actions.count()


class SOSCreateSerializer(serializers.Serializer):
    category = serializers.ChoiceField(choices=SOSAlert.Category.choices)
    description = serializers.CharField(min_length=3, max_length=3000)
    location_text = serializers.CharField(min_length=2, max_length=255)
    trip = serializers.PrimaryKeyRelatedField(queryset=Trip.objects.none(), required=False, allow_null=True)
    contact_phone = serializers.RegexField(
        r"^\+?\d{10,15}$", required=False, allow_blank=True, default="",
        error_messages={"invalid": "Enter a valid phone number: 10-15 digits, optional leading +."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None:
            self.fields["trip"].queryset = trips_visible_to(request.user)


class AcknowledgeSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class ResolveSerializer(serializers.Serializer):
    resolution_summary = serializers.CharField(min_length=5, max_length=3000)


class ActionCreateSerializer(serializers.Serializer):
    action_type = serializers.ChoiceField(
        choices=[(t.value, t.label) for t in (*STAFF_ACTION_TYPES, SOSAction.ActionType.DRIVER_NOTE)]
    )
    description = serializers.CharField(required=False, allow_blank=True, max_length=2000, default="")

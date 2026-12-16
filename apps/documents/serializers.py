from django.core.exceptions import ValidationError as DjangoValidationError
from django.urls import reverse
from rest_framework import serializers

from apps.core.validators import validate_upload
from apps.drivers.models import DriverProfile
from apps.trips.models import Trip
from apps.vehicles.models import Vehicle

from . import services
from .constants import DRIVER_DOCUMENT_TYPES, TRIP_DOCUMENT_TYPES, VEHICLE_DOCUMENT_TYPES
from .models import Document

DETAIL_FIELDS = ["document_type", "document_number", "issue_date", "expiry_date", "notes"]


class DocumentSerializer(serializers.ModelSerializer):
    driver_name = serializers.SerializerMethodField()
    vehicle_registration = serializers.CharField(source="vehicle.registration_number", read_only=True, default=None)
    trip_no = serializers.CharField(source="trip.trip_no", read_only=True, default=None)
    download_url = serializers.SerializerMethodField()
    is_expired = serializers.BooleanField(read_only=True)
    days_to_expiry = serializers.IntegerField(read_only=True)

    class Meta:
        model = Document
        fields = [
            "id", "owner_type", "driver", "driver_name", "vehicle", "vehicle_registration", "trip", "trip_no",
            *DETAIL_FIELDS, "original_filename", "download_url", "is_verified", "verified_by",
            "verified_at", "verification_remarks", "is_expired", "days_to_expiry",
            "uploaded_by", "created_at", "updated_at",
        ]
        read_only_fields = fields

    def get_driver_name(self, obj) -> str | None:
        if not obj.driver_id:
            return None
        return obj.driver.user.get_full_name() or obj.driver.user.username

    def get_download_url(self, obj) -> str:
        path = reverse("document-download", args=[obj.pk])
        request = self.context.get("request")
        return request.build_absolute_uri(path) if request else path


class _DocumentValidationMixin:
    def validate_file(self, value):
        try:
            validate_upload(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages))
        return value

    def _check(self, document_type, owner, issue_date, expiry_date):
        allowed = {"driver": DRIVER_DOCUMENT_TYPES, "vehicle": VEHICLE_DOCUMENT_TYPES,
                   "trip": TRIP_DOCUMENT_TYPES}[owner]
        if document_type not in allowed:
            raise serializers.ValidationError(
                {"document_type": f"'{document_type}' is not a valid document type for a {owner}."}
            )
        if issue_date and expiry_date and expiry_date < issue_date:
            raise serializers.ValidationError({"expiry_date": "Expiry date cannot be before the issue date."})


class DocumentCreateSerializer(_DocumentValidationMixin, serializers.ModelSerializer):
    driver = serializers.PrimaryKeyRelatedField(queryset=DriverProfile.objects.all(), required=False)
    vehicle = serializers.PrimaryKeyRelatedField(queryset=Vehicle.objects.all(), required=False)
    trip = serializers.PrimaryKeyRelatedField(queryset=Trip.objects.all(), required=False)

    class Meta:
        model = Document
        fields = ["driver", "vehicle", "trip", *DETAIL_FIELDS, "file"]

    def validate(self, attrs):
        owners = [name for name in ("driver", "vehicle", "trip") if name in attrs]
        if len(owners) != 1:
            raise serializers.ValidationError("Provide exactly one of 'driver', 'vehicle' or 'trip'.")
        self._check(attrs["document_type"], owners[0], attrs.get("issue_date"), attrs.get("expiry_date"))
        return attrs

    def create(self, validated_data):
        return services.create_document(uploaded_by=self.context["request"].user, **validated_data)


class DocumentUpdateSerializer(_DocumentValidationMixin, serializers.ModelSerializer):
    """Owner (driver/vehicle) cannot be changed. A new file is optional."""

    class Meta:
        model = Document
        fields = [*DETAIL_FIELDS, "file"]
        extra_kwargs = {"file": {"required": False}}

    def validate(self, attrs):
        doc = self.instance
        owner = "driver" if doc.driver_id else "vehicle" if doc.vehicle_id else "trip"
        self._check(
            attrs.get("document_type", doc.document_type),
            owner,
            attrs.get("issue_date", doc.issue_date),
            attrs.get("expiry_date", doc.expiry_date),
        )
        return attrs

    def update(self, instance, validated_data):
        return services.update_document(instance, **validated_data)


class VerifySerializer(serializers.Serializer):
    remarks = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")

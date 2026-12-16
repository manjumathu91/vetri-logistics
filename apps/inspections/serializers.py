from datetime import date

from django.core.exceptions import ValidationError as DjangoValidationError
from django.urls import reverse
from rest_framework import serializers

from apps.core.validators import validate_photo
from apps.vehicles.models import Vehicle

from .models import MAX_PHOTOS, InspectionPhoto, VehicleInspection


class InspectionPhotoSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = InspectionPhoto
        fields = ["id", "original_filename", "download_url", "created_at"]
        read_only_fields = fields

    def get_download_url(self, obj) -> str:
        path = reverse("inspection-photo-download", kwargs={"pk": obj.inspection_id, "photo_id": obj.pk})
        request = self.context.get("request")
        return request.build_absolute_uri(path) if request else path


class InspectionSerializer(serializers.ModelSerializer):
    vehicle_registration = serializers.CharField(source="vehicle.registration_number", read_only=True)
    inspector_name = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    photos = InspectionPhotoSerializer(many=True, read_only=True)

    class Meta:
        model = VehicleInspection
        fields = ["id", "vehicle", "vehicle_registration", "inspected_on", "engine", "tyres", "brakes", "lights",
                  "general", "status", "status_display", "remarks", "inspector", "inspector_name", "photos",
                  "created_at"]
        read_only_fields = fields

    def get_inspector_name(self, obj) -> str:
        return obj.inspector.get_full_name() or obj.inspector.username


class InspectionCreateSerializer(serializers.ModelSerializer):
    vehicle = serializers.PrimaryKeyRelatedField(queryset=Vehicle.objects.all())
    photos = serializers.ListField(
        child=serializers.FileField(), required=False, allow_empty=True, max_length=MAX_PHOTOS, write_only=True
    )

    class Meta:
        model = VehicleInspection
        fields = ["vehicle", "inspected_on", "engine", "tyres", "brakes", "lights", "general", "status",
                  "remarks", "photos"]

    def validate_inspected_on(self, value):
        if value > date.today():
            raise serializers.ValidationError("Cannot be in the future.")
        return value

    def validate_photos(self, files):
        for photo in files:
            try:
                validate_photo(photo)
            except DjangoValidationError as exc:
                raise serializers.ValidationError(list(exc.messages))
        return files

    def validate(self, attrs):
        needs_note = attrs["status"] in (VehicleInspection.Status.FAILED, VehicleInspection.Status.NEEDS_REPAIR)
        if needs_note and not attrs.get("remarks", "").strip():
            raise serializers.ValidationError({"remarks": "Remarks are required when the inspection failed or needs repair."})
        return attrs

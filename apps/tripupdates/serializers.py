import os

from django.urls import reverse
from rest_framework import serializers

from .models import MAX_PHOTOS_PER_UPDATE, PHOTO_EXTENSIONS, TripUpdate, TripUpdateAttachment


class AttachmentSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = TripUpdateAttachment
        fields = ["id", "original_filename", "download_url", "created_at"]
        read_only_fields = fields

    def get_download_url(self, obj) -> str:
        path = reverse("trip-update-attachment-download", args=[obj.update.trip_id, obj.update_id, obj.pk])
        request = self.context.get("request")
        return request.build_absolute_uri(path) if request else path


class TripUpdateSerializer(serializers.ModelSerializer):
    trip_no = serializers.CharField(source="trip.trip_no", read_only=True)
    created_by_name = serializers.SerializerMethodField()
    update_type_display = serializers.CharField(source="get_update_type_display", read_only=True)
    attachments = AttachmentSerializer(many=True, read_only=True)

    class Meta:
        model = TripUpdate
        fields = ["id", "trip", "trip_no", "update_type", "update_type_display", "location_text",
                  "progress_percent", "odometer_km", "notes", "attachments", "created_by",
                  "created_by_name", "created_at"]
        read_only_fields = fields

    def get_created_by_name(self, obj) -> str:
        return obj.created_by.get_full_name() or obj.created_by.username


class TripUpdateCreateSerializer(serializers.ModelSerializer):
    photos = serializers.ListField(
        child=serializers.FileField(), required=False, allow_empty=True, max_length=MAX_PHOTOS_PER_UPDATE,
        write_only=True,
    )

    class Meta:
        model = TripUpdate
        fields = ["update_type", "location_text", "progress_percent", "odometer_km", "notes", "photos"]

    def validate_photos(self, files):
        for photo in files:
            ext = os.path.splitext(photo.name)[1].lower().lstrip(".")
            if ext not in PHOTO_EXTENSIONS:
                raise serializers.ValidationError(
                    f"'{photo.name}': photos must be {', '.join(sorted(PHOTO_EXTENSIONS))} files."
                )
            from django.core.exceptions import ValidationError as DjangoValidationError

            from apps.core.validators import validate_upload

            try:
                validate_upload(photo)
            except DjangoValidationError as exc:
                raise serializers.ValidationError(list(exc.messages))
        return files

    def validate_location_text(self, value):
        return value.strip()

    def validate(self, attrs):
        trip = self.context["trip"]
        kind = attrs["update_type"]
        location, notes = attrs.get("location_text", ""), attrs.get("notes", "").strip()
        attrs["notes"] = notes
        percent, km = attrs.get("progress_percent"), attrs.get("odometer_km")
        photos = attrs.get("photos") or []

        if kind == TripUpdate.UpdateType.LOCATION and not location:
            raise serializers.ValidationError({"location_text": "Enter the current location."})
        if kind == TripUpdate.UpdateType.DELAY and not notes:
            raise serializers.ValidationError({"notes": "Describe the reason for the delay."})
        if kind == TripUpdate.UpdateType.PROGRESS and not (notes or percent is not None):
            raise serializers.ValidationError({"notes": "Give progress notes or a progress percentage."})
        if not (location or notes or percent is not None or km is not None or photos):
            raise serializers.ValidationError("Provide at least a location, notes, progress, odometer or photo.")

        if percent is not None:
            previous = (
                trip.updates.exclude(progress_percent__isnull=True)
                .order_by("-progress_percent").values_list("progress_percent", flat=True).first()
            )
            if previous is not None and percent < previous:
                raise serializers.ValidationError(
                    {"progress_percent": f"Cannot be lower than the previous report ({previous}%)."}
                )
        if km is not None and km < trip.vehicle.current_odometer_km:
            raise serializers.ValidationError(
                {"odometer_km": f"Cannot be lower than the last recorded reading ({trip.vehicle.current_odometer_km} km)."}
            )
        return attrs

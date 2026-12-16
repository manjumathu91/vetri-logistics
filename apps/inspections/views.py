import mimetypes
import os

from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django_filters import rest_framework as filters
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.permissions import IsStaffRole

from .models import InspectionPhoto, VehicleInspection
from .serializers import InspectionCreateSerializer, InspectionSerializer


class InspectionFilter(filters.FilterSet):
    class Meta:
        model = VehicleInspection
        fields = ["vehicle", "status", "inspector"]


class InspectionViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet
):
    """Vehicle mechanical inspections. Admin, Manager and Supervisor may record and read them; Drivers cannot."""

    permission_classes = [IsStaffRole]
    queryset = VehicleInspection.objects.select_related("vehicle", "inspector").prefetch_related("photos")
    filterset_class = InspectionFilter
    search_fields = ["vehicle__registration_number", "remarks"]
    ordering_fields = ["inspected_on", "created_at", "status"]

    def get_serializer_class(self):
        return InspectionCreateSerializer if self.action == "create" else InspectionSerializer

    @extend_schema(request=InspectionCreateSerializer, responses={201: InspectionSerializer})
    def create(self, request, *args, **kwargs):
        serializer = InspectionCreateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        photos = data.pop("photos", [])
        with transaction.atomic():
            inspection = VehicleInspection.objects.create(inspector=request.user, **data)
            for photo in photos:
                InspectionPhoto.objects.create(inspection=inspection, file=photo, original_filename=photo.name[:255])
        inspection = self.get_queryset().get(pk=inspection.pk)
        return Response(
            InspectionSerializer(inspection, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED
        )

    @extend_schema(responses={(200, "application/octet-stream"): bytes})
    @action(detail=True, methods=["get"], url_path=r"photos/(?P<photo_id>\d+)/download", url_name="photo-download")
    def photo_download(self, request, pk=None, photo_id=None):
        photo = get_object_or_404(InspectionPhoto, pk=photo_id, inspection=self.get_object())
        name = photo.original_filename or os.path.basename(photo.file.name)
        return FileResponse(
            photo.file.open("rb"), content_type=mimetypes.guess_type(name)[0] or "application/octet-stream", filename=name
        )

import mimetypes
import os

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsDriver
from apps.trips.access import trips_visible_to

from . import services
from .filters import TripUpdateFilter
from .models import TripUpdate, TripUpdateAttachment
from .serializers import TripUpdateCreateSerializer, TripUpdateSerializer


def _updates():
    return TripUpdate.objects.select_related("trip", "created_by").prefetch_related("attachments")


class TripUpdateListCreateView(generics.ListCreateAPIView):
    """GET: updates of one trip (Admin, Manager, assigned Supervisor, assigned Driver).
    POST: the assigned Driver posts an update while the trip is IN_PROGRESS (JSON or multipart with photos)."""

    filterset_class = TripUpdateFilter
    ordering_fields = ["created_at", "update_type"]

    def get_permissions(self):
        return [IsDriver()] if self.request.method == "POST" else [IsAuthenticated()]

    def get_trip(self):
        return get_object_or_404(trips_visible_to(self.request.user), pk=self.kwargs["trip_id"])

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return TripUpdate.objects.none()
        return _updates().filter(trip=self.get_trip())

    def get_serializer_class(self):
        return TripUpdateCreateSerializer if self.request.method == "POST" else TripUpdateSerializer

    @extend_schema(request=TripUpdateCreateSerializer, responses={201: TripUpdateSerializer})
    def post(self, request, *args, **kwargs):
        trip = self.get_trip()
        serializer = TripUpdateCreateSerializer(data=request.data, context={"trip": trip, "request": request})
        serializer.is_valid(raise_exception=True)
        update = services.add_update(trip, actor=request.user, **serializer.validated_data)
        update = _updates().get(pk=update.pk)
        return Response(TripUpdateSerializer(update, context={"request": request}).data,
                        status=status.HTTP_201_CREATED)


class TripUpdateDetailView(generics.RetrieveAPIView):
    serializer_class = TripUpdateSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return TripUpdate.objects.none()
        trip = get_object_or_404(trips_visible_to(self.request.user), pk=self.kwargs["trip_id"])
        return _updates().filter(trip=trip)


class TripUpdateAttachmentDownloadView(APIView):
    """Authenticated download of an update photo, scoped like the update itself."""

    @extend_schema(responses={(200, "application/octet-stream"): bytes})
    def get(self, request, trip_id, pk, attachment_id):
        trip = get_object_or_404(trips_visible_to(request.user), pk=trip_id)
        attachment = get_object_or_404(
            TripUpdateAttachment.objects.select_related("update"),
            pk=attachment_id, update_id=pk, update__trip=trip,
        )
        if not attachment.file:
            raise NotFound("This attachment has no file.")
        name = attachment.original_filename or os.path.basename(attachment.file.name)
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return FileResponse(attachment.file.open("rb"), content_type=content_type, filename=name)


class AllTripUpdatesView(generics.ListAPIView):
    """Recent driver updates across the trips the caller may see (dashboards)."""

    serializer_class = TripUpdateSerializer
    filterset_class = TripUpdateFilter
    search_fields = ["location_text", "notes", "trip__trip_no"]
    ordering_fields = ["created_at", "update_type"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return TripUpdate.objects.none()
        return _updates().filter(trip__in=trips_visible_to(self.request.user))

from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.core.constants import Role
from apps.core.mixins import READ_ANY_ROLE, ActionPermissionMixin
from apps.core.permissions import IsDriver, IsSupervisor

from . import services
from .filters import DriverFilter
from .models import DriverProfile
from .serializers import DriverCreateSerializer, DriverSerializer, DriverUpdateSerializer


class DriverViewSet(ActionPermissionMixin, viewsets.ModelViewSet):
    """Admin/Manager manage drivers; Supervisor reads all; Driver reads only their own profile."""

    queryset = DriverProfile.objects.select_related("user").all()
    filterset_class = DriverFilter
    search_fields = ["employee_code", "license_number", "user__username",
                     "user__first_name", "user__last_name", "user__phone"]
    ordering_fields = ["employee_code", "license_expiry", "created_at", "status"]
    action_permissions = {
        "list": READ_ANY_ROLE,
        "retrieve": READ_ANY_ROLE,
        "me": [IsDriver],
        "available": [IsSupervisor],
    }

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_authenticated and user.role == Role.DRIVER:
            qs = qs.filter(user=user)
        return qs

    def get_serializer_class(self):
        if self.action == "create":
            return DriverCreateSerializer
        if self.action in ("update", "partial_update"):
            return DriverUpdateSerializer
        return DriverSerializer

    @extend_schema(request=DriverCreateSerializer, responses={201: DriverSerializer})
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = serializer.save()
        return Response(DriverSerializer(profile).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=DriverUpdateSerializer, responses=DriverSerializer)
    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(
            instance, data=request.data, partial=kwargs.pop("partial", False)
        )
        serializer.is_valid(raise_exception=True)
        profile = serializer.save()
        return Response(DriverSerializer(profile).data)

    @extend_schema(responses={204: None})
    def destroy(self, request, *args, **kwargs):
        services.deactivate_driver(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(responses=DriverSerializer)
    @action(detail=False, methods=["get"])
    def me(self, request):
        profile = DriverProfile.objects.select_related("user").filter(user=request.user).first()
        if profile is None:
            raise NotFound("No driver profile exists for your account.")
        return Response(DriverSerializer(profile).data)

    @extend_schema(responses={200: None})
    @action(detail=False, methods=["get"])
    def available(self, request):
        """Drivers a Supervisor may assign to ?trip=<id> (one of their own trips), each flagged
        `available` with the reason when not. Uses the same rules as the trip verification checks."""
        from apps.trips.access import trips_visible_to
        from apps.trips.checks import find_conflicts
        from apps.trips.models import Trip

        trip_id = request.query_params.get("trip")
        if not (trip_id or "").isdigit():
            raise ValidationError({"trip": ["Provide the trip id as ?trip=<id>."]})
        trip = get_object_or_404(trips_visible_to(request.user, Trip.objects.select_related("vehicle")), pk=trip_id)
        rows = []
        for driver in self.filter_queryset(self.get_queryset()).filter(status=DriverProfile.Status.ACTIVE):
            reasons = []
            if not driver.user.is_active:
                reasons.append("Login account is disabled.")
            if driver.license_expiry < trip.trip_date:
                reasons.append(f"Licence expires {driver.license_expiry:%d-%m-%Y}, before the trip date.")
            for other in find_conflicts(trip, driver=driver):
                reasons.append(f"Already scheduled on trip {other.trip_no}.")
            rows.append({
                "id": driver.pk,
                "name": driver.user.get_full_name() or driver.user.username,
                "phone": driver.user.phone,
                "employee_code": driver.employee_code,
                "license_number": driver.license_number,
                "license_expiry": driver.license_expiry,
                "license_days_to_expiry": driver.license_days_to_expiry,
                "status": driver.status,
                "available": not reasons,
                "unavailable_reason": " ".join(reasons),
            })
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(page if page is not None else rows)

from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.response import Response

from apps.core.mixins import ActionPermissionMixin
from apps.core.permissions import IsStaffRole

from .filters import VehicleFilter
from .models import Vehicle
from .serializers import VehicleSerializer


class VehicleViewSet(ActionPermissionMixin, viewsets.ModelViewSet):
    """Admin/Manager manage vehicles; Supervisor can view. Drivers have no access to this list."""

    queryset = Vehicle.objects.all()
    serializer_class = VehicleSerializer
    filterset_class = VehicleFilter
    search_fields = ["registration_number", "make", "model", "chassis_number"]
    ordering_fields = ["registration_number", "status", "created_at", "current_odometer_km"]
    action_permissions = {"list": [IsStaffRole], "retrieve": [IsStaffRole]}

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @extend_schema(responses={204: None})
    def destroy(self, request, *args, **kwargs):
        vehicle = self.get_object()
        vehicle.status = Vehicle.Status.INACTIVE
        vehicle.save(update_fields=["status", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)

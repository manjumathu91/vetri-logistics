from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.response import Response

from apps.core.mixins import ActionPermissionMixin
from apps.core.permissions import IsStaffRole

from .models import Mechanic
from .serializers import MechanicSerializer


class MechanicViewSet(ActionPermissionMixin, viewsets.ModelViewSet):
    """Admin/Manager manage the mechanic directory; Supervisor can view. DELETE deactivates."""

    queryset = Mechanic.objects.all()
    serializer_class = MechanicSerializer
    filterset_fields = ["is_active", "city", "specialization"]
    search_fields = ["name", "shop_name", "phone", "city", "specialization"]
    ordering_fields = ["name", "city", "created_at"]
    action_permissions = {"list": [IsStaffRole], "retrieve": [IsStaffRole]}

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @extend_schema(responses={204: None})
    def destroy(self, request, *args, **kwargs):
        mechanic = self.get_object()
        mechanic.is_active = False
        mechanic.save(update_fields=["is_active", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)

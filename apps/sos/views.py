from django.db.models import Count
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.mixins import ActionPermissionMixin
from apps.core.permissions import IsDriver, IsStaffRole

from . import services
from .access import sos_visible_to
from .filters import SOSFilter
from .models import SOSAlert
from .serializers import (
    ADVISORY,
    AcknowledgeSerializer,
    ActionCreateSerializer,
    ResolveSerializer,
    SOSActionSerializer,
    SOSAlertSerializer,
    SOSCreateSerializer,
)


class SOSViewSet(
    ActionPermissionMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Emergency SOS (internal company alert only; the police are never contacted by the system).

    Driver raises an SOS. Admin, Manager and the trip's Supervisor receive it, acknowledge it, record the
    actions taken and resolve it. A Driver sees only their own alerts.
    """

    throttle_classes: list = []  # an emergency must never be rate limited
    filterset_class = SOSFilter
    search_fields = ["description", "location_text", "trip__trip_no", "raised_by__first_name",
                     "raised_by__last_name", "raised_by__username", "resolution_summary"]
    ordering_fields = ["created_at", "status", "category"]
    default_permissions = [IsDriver]
    action_permissions = {
        "list": [IsAuthenticated], "retrieve": [IsAuthenticated], "summary": [IsAuthenticated],
        "actions": [IsAuthenticated],  # role rules are enforced in the service
        "acknowledge": [IsStaffRole], "resolve": [IsStaffRole],
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SOSAlert.objects.none()
        return sos_visible_to(self.request.user).select_related(
            "raised_by", "driver", "trip__supervisor", "trip__vehicle", "acknowledged_by", "resolved_by"
        )

    def get_serializer_class(self):
        return {
            "create": SOSCreateSerializer, "acknowledge": AcknowledgeSerializer, "resolve": ResolveSerializer,
        }.get(self.action, SOSAlertSerializer)

    def _detail(self, alert):
        alert = self.get_queryset().get(pk=alert.pk)
        return SOSAlertSerializer(alert, context=self.get_serializer_context()).data

    @extend_schema(request=SOSCreateSerializer, responses={201: SOSAlertSerializer})
    def create(self, request):
        serializer = SOSCreateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        alert, created = services.raise_sos(actor=request.user, **serializer.validated_data)
        data = self._detail(alert)
        data["advisory"] = ADVISORY
        data["duplicate"] = not created
        return Response(data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @extend_schema(request=AcknowledgeSerializer, responses=SOSAlertSerializer)
    @action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        serializer = AcknowledgeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        alert = services.acknowledge(self.get_object(), actor=request.user, **serializer.validated_data)
        return Response(self._detail(alert))

    @extend_schema(request=ResolveSerializer, responses=SOSAlertSerializer)
    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        serializer = ResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        alert = services.resolve(self.get_object(), actor=request.user, **serializer.validated_data)
        return Response(self._detail(alert))

    @extend_schema(
        methods=["GET"], responses=SOSActionSerializer(many=True),
    )
    @extend_schema(methods=["POST"], request=ActionCreateSerializer, responses={201: SOSActionSerializer})
    @action(detail=True, methods=["get", "post"])
    def actions(self, request, pk=None):
        """GET: the action-taken history. POST: record an action (staff) or a driver note."""
        alert = self.get_object()
        if request.method == "GET":
            return Response(SOSActionSerializer(alert.actions.select_related("actor"), many=True).data)
        serializer = ActionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = services.add_action(alert, actor=request.user, **serializer.validated_data)
        return Response(SOSActionSerializer(record).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: None})
    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Counts for dashboards (respects the list filters and the caller's visibility)."""
        qs = self.filter_queryset(sos_visible_to(request.user)).order_by()
        by_status = {s: 0 for s in SOSAlert.Status.values}
        for row in qs.values("status").annotate(n=Count("id")):
            by_status[row["status"]] = row["n"]
        by_category = {c: 0 for c in SOSAlert.Category.values}
        for row in qs.values("category").annotate(n=Count("id")):
            by_category[row["category"]] = row["n"]
        return Response({
            "by_status": by_status, "by_category": by_category,
            "active": by_status["OPEN"] + by_status["ACKNOWLEDGED"], "unacknowledged": by_status["OPEN"],
        })

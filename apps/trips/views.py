from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.mixins import ActionPermissionMixin
from apps.core.permissions import IsAdmin, IsAdminOrManager, IsDriver, IsManager, IsStaffRole, IsSupervisor

from . import services
from .access import trips_visible_to
from .filters import TripFilter
from .models import Trip
from .serializers import (
    AssignDriverSerializer,
    AssignSupervisorSerializer,
    CompleteTripSerializer,
    CompletionReportSerializer,
    EndTripSerializer,
    ReasonSerializer,
    RemarksSerializer,
    StartTripSerializer,
    TripCompletionVerificationSerializer,
    TripCreateSerializer,
    TripDetailSerializer,
    TripHistorySerializer,
    TripListSerializer,
    TripUpdateSerializer,
    TripVerificationSerializer,
    VerifyCompletionSerializer,
    VerifyTripSerializer,
)


class TripViewSet(
    ActionPermissionMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Trips and their approval workflow.

    Visibility: Admin and Manager see all trips; a Supervisor only trips assigned to them;
    a Driver only trips assigned to them. Trips are never deleted (use cancel).
    """

    queryset = Trip.objects.select_related("created_by", "supervisor", "driver__user", "vehicle")
    filterset_class = TripFilter
    search_fields = ["trip_no", "origin", "destination", "customer_name", "vehicle__registration_number"]
    ordering_fields = ["scheduled_start", "created_at", "status", "trip_no"]
    default_permissions = [IsManager]
    action_permissions = {
        "list": [IsAuthenticated],
        "retrieve": [IsAuthenticated],
        "create": [IsManager],
        "update": [IsManager],
        "partial_update": [IsManager],
        "assign_supervisor": [IsManager],
        "manager_approve": [IsManager],
        "manager_reject": [IsManager], "manager_request_correction": [IsManager],
        "admin_approve": [IsAdmin],
        "admin_reject": [IsAdmin],
        "cancel": [IsAdminOrManager],
        "assign_driver": [IsSupervisor],
        "verify": [IsSupervisor],
        "submit_to_manager": [IsSupervisor],
        "start": [IsDriver],
        "end": [IsDriver],
        "complete": [IsDriver],
        "completion_report": [IsAuthenticated],
        "summary": [IsAuthenticated],
        "verify_completion": [IsSupervisor],
        "manager_approve_completion": [IsManager],
        "manager_return_completion": [IsManager],
        "admin_close": [IsAdmin],
        "admin_return_completion": [IsAdmin],
        "completion_verifications": [IsStaffRole],
        "checks": [IsStaffRole],
        "approval_history": [IsStaffRole],
        "verifications": [IsStaffRole],
    }

    # ---- scoping
    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return qs.none()
        return trips_visible_to(self.request.user, qs)

    def get_serializer_class(self):
        return {
            "list": TripListSerializer,
            "create": TripCreateSerializer,
            "update": TripUpdateSerializer,
            "partial_update": TripUpdateSerializer,
            "assign_supervisor": AssignSupervisorSerializer,
            "assign_driver": AssignDriverSerializer,
            "verify": VerifyTripSerializer,
            "manager_reject": ReasonSerializer, "manager_request_correction": ReasonSerializer,
            "admin_reject": ReasonSerializer,
            "cancel": ReasonSerializer,
            "manager_approve": RemarksSerializer,
            "admin_approve": RemarksSerializer,
            "submit_to_manager": RemarksSerializer,
            "start": StartTripSerializer,
            "end": EndTripSerializer,
            "complete": CompleteTripSerializer,
            "completion_report": CompletionReportSerializer,
            "approval_history": TripHistorySerializer,
            "verifications": TripVerificationSerializer,
            "verify_completion": VerifyCompletionSerializer,
            "manager_approve_completion": RemarksSerializer,
            "manager_return_completion": ReasonSerializer,
            "admin_close": RemarksSerializer,
            "admin_return_completion": ReasonSerializer,
            "completion_verifications": TripCompletionVerificationSerializer,
        }.get(self.action, TripDetailSerializer)

    def _detail(self, trip):
        trip = self.get_queryset().get(pk=trip.pk)
        return Response(TripDetailSerializer(trip, context=self.get_serializer_context()).data)

    def _validated(self, request, serializer_class=None):
        serializer = (serializer_class or self.get_serializer_class())(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    # ---- manager: create / edit / assign supervisor
    @extend_schema(request=TripCreateSerializer, responses={201: TripDetailSerializer})
    def create(self, request, *args, **kwargs):
        serializer = TripCreateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        trip = serializer.save()
        response = self._detail(trip)
        response.status_code = status.HTTP_201_CREATED
        return response

    @extend_schema(request=TripUpdateSerializer, responses=TripDetailSerializer)
    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = TripUpdateSerializer(
            instance, data=request.data, partial=kwargs.pop("partial", False),
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        return self._detail(serializer.save())

    @extend_schema(request=AssignSupervisorSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="assign-supervisor")
    def assign_supervisor(self, request, pk=None):
        data = self._validated(request)
        trip = services.assign_supervisor(self.get_object(), data["supervisor"], request.user)
        return self._detail(trip)

    # ---- supervisor
    @extend_schema(request=AssignDriverSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="assign-driver")
    def assign_driver(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.assign_driver(self.get_object(), data["driver"], request.user))

    @extend_schema(responses={200: None})
    @action(detail=True, methods=["get"])
    def checks(self, request, pk=None):
        """Automated verification findings (empty lists mean no problem found)."""
        results = services.get_checks(self.get_object())
        return Response({**results, "all_clear": not any(results.values())})

    @extend_schema(request=VerifyTripSerializer, responses={201: TripVerificationSerializer})
    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        data = self._validated(request)
        verification = services.verify_trip(self.get_object(), actor=request.user, **data)
        return Response(TripVerificationSerializer(verification).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=RemarksSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="submit-to-manager")
    def submit_to_manager(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.submit_to_manager(self.get_object(), actor=request.user, **data))

    # ---- manager decision
    @extend_schema(request=RemarksSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="manager-approve")
    def manager_approve(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.manager_approve(self.get_object(), actor=request.user, **data))

    @extend_schema(request=ReasonSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="manager-reject")
    def manager_reject(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.manager_reject(self.get_object(), actor=request.user, **data))

    @extend_schema(request=ReasonSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="manager-request-correction")
    def manager_request_correction(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.manager_request_correction(self.get_object(), actor=request.user, **data))

    # ---- admin final decision
    @extend_schema(request=RemarksSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="admin-approve")
    def admin_approve(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.admin_approve(self.get_object(), actor=request.user, **data))

    @extend_schema(request=ReasonSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="admin-reject")
    def admin_reject(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.admin_reject(self.get_object(), actor=request.user, **data))

    @extend_schema(request=ReasonSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.cancel_trip(self.get_object(), actor=request.user, **data))

    # ---- driver
    @extend_schema(request=StartTripSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.start_trip(self.get_object(), actor=request.user, **data))

    @extend_schema(request=EndTripSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"])
    def end(self, request, pk=None):
        """Driver records the ending kilometre reading and arrival time (trip stays IN_PROGRESS)."""
        data = self._validated(request)
        return self._detail(services.end_trip(self.get_object(), actor=request.user, **data))

    @extend_schema(request=CompleteTripSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        """Driver files the final completion report; the trip becomes COMPLETED."""
        data = self._validated(request)
        return self._detail(services.complete_trip(self.get_object(), actor=request.user, **data))

    # ---- post-trip completion workflow (steps 8-10)
    @extend_schema(request=VerifyCompletionSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="verify-completion")
    def verify_completion(self, request, pk=None):
        """Supervisor verifies the Driver's completion and submits it to the Manager."""
        data = self._validated(request)
        return self._detail(services.verify_completion(self.get_object(), actor=request.user, **data))

    @extend_schema(request=RemarksSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="manager-approve-completion")
    def manager_approve_completion(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.manager_approve_completion(self.get_object(), actor=request.user, **data))

    @extend_schema(request=ReasonSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="manager-return-completion")
    def manager_return_completion(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.manager_return_completion(self.get_object(), actor=request.user, **data))

    @extend_schema(request=RemarksSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="admin-close")
    def admin_close(self, request, pk=None):
        """Admin's final closure of a trip whose completion the Manager approved."""
        data = self._validated(request)
        return self._detail(services.admin_close_trip(self.get_object(), actor=request.user, **data))

    @extend_schema(request=ReasonSerializer, responses=TripDetailSerializer)
    @action(detail=True, methods=["post"], url_path="admin-return-completion")
    def admin_return_completion(self, request, pk=None):
        data = self._validated(request)
        return self._detail(services.admin_return_completion(self.get_object(), actor=request.user, **data))

    @extend_schema(responses=TripCompletionVerificationSerializer(many=True))
    @action(detail=True, methods=["get"], url_path="completion-verifications")
    def completion_verifications(self, request, pk=None):
        trip = self.get_object()
        return Response(TripCompletionVerificationSerializer(
            trip.completion_verifications.select_related("verified_by"), many=True).data)

    @extend_schema(responses=CompletionReportSerializer)
    @action(detail=True, methods=["get"], url_path="completion-report")
    def completion_report(self, request, pk=None):
        trip = self.get_object()
        report = getattr(trip, "completion_report", None)
        if report is None:
            raise NotFound("This trip has no completion report yet.")
        return Response(CompletionReportSerializer(report).data)

    @extend_schema(responses={200: None})
    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Role-scoped trip counts for the Supervisor and Driver dashboards."""
        from .summary import trip_summary

        return Response(trip_summary(request.user))

    # ---- read-only audit data
    @extend_schema(responses=TripHistorySerializer(many=True))
    @action(detail=True, methods=["get"], url_path="approval-history")
    def approval_history(self, request, pk=None):
        trip = self.get_object()
        return Response(TripHistorySerializer(trip.history.select_related("actor"), many=True).data)

    @extend_schema(responses=TripVerificationSerializer(many=True))
    @action(detail=True, methods=["get"])
    def verifications(self, request, pk=None):
        trip = self.get_object()
        return Response(
            TripVerificationSerializer(trip.verifications.select_related("verified_by"), many=True).data
        )

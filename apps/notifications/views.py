from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.mixins import ActionPermissionMixin
from apps.core.permissions import IsAdmin

from . import service
from .constants import EventType
from .filters import DeliveryLogFilter, NotificationFilter
from .models import DeviceToken, Notification, NotificationDelivery
from .serializers import (
    DeliveryLogSerializer,
    DeviceTokenSerializer,
    NotificationSerializer,
    UnregisterDeviceSerializer,
)


class NotificationViewSet(
    ActionPermissionMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Every role sees only their own notifications (Admin included).

    Admin-only delivery diagnostics live under /notification-deliveries/.
    """

    serializer_class = NotificationSerializer
    filterset_class = NotificationFilter
    search_fields = ["title", "body"]
    ordering_fields = ["created_at", "is_read", "priority"]
    default_permissions = [IsAuthenticated]
    action_permissions = {"send_test": [IsAdmin]}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Notification.objects.none()
        return Notification.objects.filter(recipient=self.request.user).prefetch_related("deliveries")

    @extend_schema(request=None, responses=NotificationSerializer)
    @action(detail=True, methods=["post"])
    def read(self, request, pk=None):
        notification = service.mark_read(self.get_object())
        return Response(NotificationSerializer(notification).data)

    @extend_schema(request=None, responses={200: None})
    @action(detail=False, methods=["post"], url_path="read-all")
    def read_all(self, request):
        return Response({"updated": service.mark_all_read(request.user)})

    @extend_schema(responses={200: None})
    @action(detail=False, methods=["get"], url_path="unread-count")
    def unread_count(self, request):
        return Response({"unread": Notification.objects.filter(recipient=request.user, is_read=False).count()})

    @extend_schema(request=None, responses={201: NotificationSerializer})
    @action(detail=False, methods=["post"], url_path="send-test")
    def send_test(self, request):
        """Admin: send a TEST notification to yourself on every channel to verify configuration."""
        created = service.notify(EventType.TEST, [request.user])
        notification = Notification.objects.prefetch_related("deliveries").get(pk=created[0].pk)
        return Response(NotificationSerializer(notification).data, status=status.HTTP_201_CREATED)


class DeviceViewSet(
    mixins.ListModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet
):
    """Push tokens of the current user's devices."""

    serializer_class = DeviceTokenSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return DeviceToken.objects.none()
        return DeviceToken.objects.filter(user=self.request.user)

    @extend_schema(request=DeviceTokenSerializer, responses={201: DeviceTokenSerializer})
    def create(self, request):
        """Register (or refresh) this device's push token. 201 when new, 200 when it already existed."""
        serializer = DeviceTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        device, created = service.register_device(
            request.user, serializer.validated_data["token"], serializer.validated_data["platform"]
        )
        return Response(
            DeviceTokenSerializer(device).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(request=UnregisterDeviceSerializer, responses={204: None})
    @action(detail=False, methods=["post"])
    def unregister(self, request):
        """Remove a token (call on logout). Only the caller's own tokens can be removed."""
        serializer = UnregisterDeviceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        deleted, _ = DeviceToken.objects.filter(
            user=request.user, token=serializer.validated_data["token"]
        ).delete()
        if not deleted:
            raise ValidationError({"token": ["No such device token for your account."]})
        return Response(status=status.HTTP_204_NO_CONTENT)


class DeliveryLogViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Admin only: delivery history of all notifications (push/email/SMS) with errors."""

    serializer_class = DeliveryLogSerializer
    permission_classes = [IsAdmin]
    queryset = NotificationDelivery.objects.select_related("notification__recipient")
    filterset_class = DeliveryLogFilter
    search_fields = ["notification__title", "notification__recipient__username", "error"]
    ordering_fields = ["created_at", "status", "attempts"]

    @extend_schema(request=None, responses=DeliveryLogSerializer)
    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        delivery = self.get_object()
        try:
            delivery = service.retry_delivery(delivery)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(DeliveryLogSerializer(delivery).data)

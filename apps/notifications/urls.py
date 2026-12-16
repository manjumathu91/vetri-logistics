from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .views import DeliveryLogViewSet, DeviceViewSet, NotificationViewSet

router = SimpleRouter()
router.register("notifications", NotificationViewSet, basename="notification")
router.register("devices", DeviceViewSet, basename="device")
router.register("notification-deliveries", DeliveryLogViewSet, basename="delivery")

urlpatterns = [path("", include(router.urls))]

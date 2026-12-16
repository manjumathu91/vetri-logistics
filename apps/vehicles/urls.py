from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .views import VehicleViewSet

router = SimpleRouter()
router.register("vehicles", VehicleViewSet, basename="vehicle")

urlpatterns = [path("", include(router.urls))]

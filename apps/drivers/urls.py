from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .views import DriverViewSet

router = SimpleRouter()
router.register("drivers", DriverViewSet, basename="driver")

urlpatterns = [path("", include(router.urls))]

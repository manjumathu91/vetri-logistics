from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .views import TripViewSet

router = SimpleRouter()
router.register("trips", TripViewSet, basename="trip")

urlpatterns = [path("", include(router.urls))]

from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .views import MechanicViewSet

router = SimpleRouter()
router.register("mechanics", MechanicViewSet, basename="mechanic")

urlpatterns = [path("", include(router.urls))]

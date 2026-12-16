from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .views import SOSViewSet

router = SimpleRouter()
router.register("sos", SOSViewSet, basename="sos")

urlpatterns = [path("", include(router.urls))]

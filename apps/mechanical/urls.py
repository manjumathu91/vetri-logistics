from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .views import MechanicalExpenseViewSet, MechanicalIssueViewSet

router = SimpleRouter()
router.register("mechanical-issues", MechanicalIssueViewSet, basename="mechanical-issue")
router.register("mechanical-expenses", MechanicalExpenseViewSet, basename="mechanical-expense")

urlpatterns = [path("", include(router.urls))]

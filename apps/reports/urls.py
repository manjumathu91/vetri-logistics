from django.urls import path

from .views import (
    DashboardView,
    DriverPerformanceView,
    ExpensesSummaryView,
    SOSSummaryView,
    TripsSummaryView,
    VehiclePerformanceView,
)

urlpatterns = [
    path("reports/dashboard/", DashboardView.as_view(), name="report-dashboard"),
    path("reports/trips-summary/", TripsSummaryView.as_view(), name="report-trips"),
    path("reports/expenses-summary/", ExpensesSummaryView.as_view(), name="report-expenses"),
    path("reports/sos-summary/", SOSSummaryView.as_view(), name="report-sos"),
    path("reports/driver-performance/", DriverPerformanceView.as_view(), name="report-drivers"),
    path("reports/vehicle-performance/", VehiclePerformanceView.as_view(), name="report-vehicles"),
]

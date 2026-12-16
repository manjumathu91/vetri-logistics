from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsStaffRole

from . import dashboard, expense_report, performance_report, sos_report, trip_report
from .common import ReportQuerySerializer, csv_response, parse_query


class DashboardView(APIView):
    """Role-shaped overview. Admin: everything; Manager: operations; Supervisor: own trips. Drivers: 403."""

    permission_classes = [IsStaffRole]

    @extend_schema(responses={200: None})
    def get(self, request):
        return Response(dashboard.build(request.user))


class BaseReportView(APIView):
    """Report endpoint: validated filters, scoped to the caller, optional ?export=csv."""

    permission_classes = [IsStaffRole]
    name = ""
    group_choices: tuple = ()
    ordering_choices: tuple = ()

    def build(self, user, query):
        raise NotImplementedError

    @extend_schema(parameters=[ReportQuerySerializer], responses={200: None})
    def get(self, request):
        query = parse_query(request, self.group_choices, self.ordering_choices)
        report = self.build(request.user, query)
        if query.get("export") == "csv":
            rows = [{k: v for k, v in row.items() if k != "key"} for row in report["rows"]]
            return csv_response(rows, f"{self.name}-{timezone.localdate().isoformat()}.csv")
        return Response(report)


class TripsSummaryView(BaseReportView):
    name = "trips-summary"
    group_choices = trip_report.GROUP_CHOICES

    def build(self, user, query):
        return trip_report.build(user, query)


class ExpensesSummaryView(BaseReportView):
    name = "expenses-summary"
    group_choices = expense_report.GROUP_CHOICES

    def build(self, user, query):
        return expense_report.build(user, query)


class SOSSummaryView(BaseReportView):
    name = "sos-summary"
    group_choices = sos_report.GROUP_CHOICES

    def build(self, user, query):
        return sos_report.build(user, query)


class DriverPerformanceView(BaseReportView):
    name = "driver-performance"
    ordering_choices = performance_report.DRIVER_ORDERING

    def build(self, user, query):
        return performance_report.drivers(user, query)


class VehiclePerformanceView(BaseReportView):
    name = "vehicle-performance"
    ordering_choices = performance_report.VEHICLE_ORDERING

    def build(self, user, query):
        return performance_report.vehicles(user, query)

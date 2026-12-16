from django_filters import rest_framework as filters

from .models import SOSAlert


class SOSFilter(filters.FilterSet):
    date_from = filters.DateFilter(field_name="created_at", lookup_expr="date__gte")
    date_to = filters.DateFilter(field_name="created_at", lookup_expr="date__lte")
    driver = filters.NumberFilter(field_name="driver_id")
    active = filters.BooleanFilter(method="filter_active", help_text="true: OPEN or ACKNOWLEDGED.")
    unacknowledged = filters.BooleanFilter(method="filter_unacknowledged", help_text="true: still OPEN.")

    class Meta:
        model = SOSAlert
        fields = ["status", "category", "trip"]

    def filter_active(self, queryset, name, value):
        active = [SOSAlert.Status.OPEN, SOSAlert.Status.ACKNOWLEDGED]
        return queryset.filter(status__in=active) if value else queryset.exclude(status__in=active)

    def filter_unacknowledged(self, queryset, name, value):
        if value:
            return queryset.filter(status=SOSAlert.Status.OPEN)
        return queryset.exclude(status=SOSAlert.Status.OPEN)

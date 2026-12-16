from django_filters import rest_framework as filters

from .models import TripUpdate


class TripUpdateFilter(filters.FilterSet):
    date_from = filters.DateFilter(field_name="created_at", lookup_expr="date__gte")
    date_to = filters.DateFilter(field_name="created_at", lookup_expr="date__lte")
    driver = filters.NumberFilter(field_name="trip__driver_id")

    class Meta:
        model = TripUpdate
        fields = ["trip", "update_type"]

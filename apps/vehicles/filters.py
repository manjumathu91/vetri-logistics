from django.db.models import Q
from django.utils import timezone
from django_filters import rest_framework as filters

from .models import EXPIRY_FIELDS, Vehicle


class VehicleFilter(filters.FilterSet):
    expiring_in = filters.NumberFilter(
        method="filter_expiring",
        help_text="Any compliance date (insurance/fitness/permit/pollution) expires within N days.",
    )
    expired = filters.BooleanFilter(
        method="filter_expired", help_text="Any compliance date is already past."
    )

    class Meta:
        model = Vehicle
        fields = ["status", "vehicle_type", "fuel_type"]

    def filter_expiring(self, queryset, name, value):
        from datetime import timedelta

        today = timezone.localdate()
        end = today + timedelta(days=max(0, int(value)))
        q = Q()
        for field in EXPIRY_FIELDS:
            q |= Q(**{f"{field}__gte": today, f"{field}__lte": end})
        return queryset.filter(q)

    def filter_expired(self, queryset, name, value):
        today = timezone.localdate()
        q = Q()
        for field in EXPIRY_FIELDS:
            q |= Q(**{f"{field}__lt": today})
        return queryset.filter(q) if value else queryset.exclude(q)

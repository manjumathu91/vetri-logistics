from django.utils import timezone
from django_filters import rest_framework as filters

from .models import DriverProfile


class DriverFilter(filters.FilterSet):
    license_expiring_in = filters.NumberFilter(
        method="filter_expiring", help_text="Licence expires within N days (not yet expired)."
    )
    license_expired = filters.BooleanFilter(method="filter_expired")

    class Meta:
        model = DriverProfile
        fields = ["status", "city", "license_type"]

    def filter_expiring(self, queryset, name, value):
        start, end = DriverProfile.expiry_window(max(0, int(value)))
        return queryset.filter(license_expiry__gte=start, license_expiry__lte=end)

    def filter_expired(self, queryset, name, value):
        today = timezone.localdate()
        if value:
            return queryset.filter(license_expiry__lt=today)
        return queryset.filter(license_expiry__gte=today)

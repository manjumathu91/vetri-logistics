from django.utils import timezone
from django_filters import rest_framework as filters

from .models import Document


class DocumentFilter(filters.FilterSet):
    expired = filters.BooleanFilter(method="filter_expired")
    expiring_in = filters.NumberFilter(
        method="filter_expiring_in", help_text="Expires within N days (not yet expired)."
    )

    class Meta:
        model = Document
        fields = ["owner_type", "document_type", "is_verified", "driver", "vehicle", "trip"]

    def filter_expired(self, queryset, name, value):
        today = timezone.localdate()
        if value:
            return queryset.filter(expiry_date__lt=today)
        return queryset.exclude(expiry_date__lt=today)

    def filter_expiring_in(self, queryset, name, value):
        from datetime import timedelta

        today = timezone.localdate()
        end = today + timedelta(days=max(0, int(value)))
        return queryset.filter(expiry_date__gte=today, expiry_date__lte=end)

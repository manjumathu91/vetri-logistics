from django_filters import rest_framework as filters

from .constants import NEXT_ACTION_ROLE
from .models import Trip


class CharInFilter(filters.BaseInFilter, filters.CharFilter):
    pass


class TripFilter(filters.FilterSet):
    scheduled_from = filters.DateFilter(field_name="scheduled_start", lookup_expr="date__gte")
    scheduled_to = filters.DateFilter(field_name="scheduled_start", lookup_expr="date__lte")
    pending_my_action = filters.BooleanFilter(
        method="filter_pending_my_action",
        help_text="true: trips waiting for an action by the caller's role.",
    )
    has_driver = filters.BooleanFilter(
        field_name="driver", lookup_expr="isnull", exclude=True,
        help_text="true: trips with a driver assigned; false: trips still without one.",
    )
    status_in = CharInFilter(field_name="status", lookup_expr="in", help_text="Comma separated statuses.")

    class Meta:
        model = Trip
        fields = ["status", "supervisor", "driver", "vehicle", "created_by"]

    def filter_pending_my_action(self, queryset, name, value):
        role = self.request.user.role
        statuses = [s for s, r in NEXT_ACTION_ROLE.items() if r == role]
        return queryset.filter(status__in=statuses) if value else queryset.exclude(status__in=statuses)

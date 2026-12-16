from django_filters import rest_framework as filters

from .models import Notification, NotificationDelivery


class NotificationFilter(filters.FilterSet):
    date_from = filters.DateFilter(field_name="created_at", lookup_expr="date__gte")
    date_to = filters.DateFilter(field_name="created_at", lookup_expr="date__lte")

    class Meta:
        model = Notification
        fields = ["is_read", "event", "priority"]


class DeliveryLogFilter(filters.FilterSet):
    event = filters.CharFilter(field_name="notification__event")
    recipient = filters.NumberFilter(field_name="notification__recipient_id")
    date_from = filters.DateFilter(field_name="created_at", lookup_expr="date__gte")
    date_to = filters.DateFilter(field_name="created_at", lookup_expr="date__lte")

    class Meta:
        model = NotificationDelivery
        fields = ["status", "channel", "provider"]

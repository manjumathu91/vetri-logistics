from django.core.exceptions import FieldDoesNotExist
from django.utils.dateparse import parse_date
from rest_framework.filters import BaseFilterBackend


class CreatedDateFilter(BaseFilterBackend):
    """?created_from=YYYY-MM-DD&created_to=YYYY-MM-DD on any list whose model records when a row was created."""

    def filter_queryset(self, request, queryset, view):
        for field in ("created_at", "date_joined"):
            try:
                queryset.model._meta.get_field(field)
                break
            except FieldDoesNotExist:
                continue
        else:
            return queryset
        for param, lookup in (("created_from", "gte"), ("created_to", "lte")):
            try:
                day = parse_date(request.query_params.get(param, ""))
            except ValueError:
                day = None
            if day:
                queryset = queryset.filter(**{f"{field}__date__{lookup}": day})
        return queryset

"""Shared helpers for the report endpoints: query validation, date ranges, CSV export."""
import csv
import io
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers

DEFAULT_DAYS = 30
MAX_RANGE_DAYS = 731


class ReportQuerySerializer(serializers.Serializer):
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    group_by = serializers.CharField(required=False)
    export = serializers.ChoiceField(choices=["csv"], required=False)
    driver = serializers.IntegerField(required=False, min_value=1, help_text="Driver profile id")
    vehicle = serializers.IntegerField(required=False, min_value=1)
    ordering = serializers.CharField(required=False)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=500, default=100)


def parse_query(request, group_choices=(), ordering_choices=()):
    """Validate the query string. Returns a dict with date_from, date_to (always set), group_by, ..."""
    serializer = ReportQuerySerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    data = dict(serializer.validated_data)

    today = timezone.localdate()
    date_to = data.get("date_to")
    date_from = data.get("date_from")
    if date_to is None:
        date_to = today if date_from is None or date_from <= today else date_from + timedelta(days=DEFAULT_DAYS - 1)
    if date_from is None:
        date_from = date_to - timedelta(days=DEFAULT_DAYS - 1)
    errors = {}
    if date_from > date_to:
        errors["date_from"] = "Must not be after date_to."
    elif (date_to - date_from).days > MAX_RANGE_DAYS:
        errors["date_to"] = f"The range cannot exceed {MAX_RANGE_DAYS} days."
    group_by = data.get("group_by")
    if group_choices:
        group_by = group_by or group_choices[0]
        if group_by not in group_choices:
            errors["group_by"] = f"Choose one of: {', '.join(group_choices)}."
    elif group_by:
        errors["group_by"] = "This report cannot be grouped."
    ordering = data.get("ordering")
    if ordering_choices:
        ordering = ordering or ordering_choices[0]
        if ordering not in ordering_choices:
            errors["ordering"] = f"Choose one of: {', '.join(ordering_choices)}."
    elif ordering:
        errors["ordering"] = "This report cannot be ordered."
    if errors:
        raise serializers.ValidationError(errors)
    data.update(date_from=date_from, date_to=date_to, group_by=group_by, ordering=ordering)
    return data


def money(value):
    return f"{(value or Decimal('0')):.2f}"


def pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else None


def to_date(value):
    """TruncMonth returns datetimes for DateTimeFields and dates for DateFields."""
    if isinstance(value, datetime):
        return timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    return value


def filters_echo(query):
    return {"date_from": query["date_from"].isoformat(), "date_to": query["date_to"].isoformat()}


# ----------------------------------------------------------------- CSV
_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value):
    """Neutralise spreadsheet formula injection in text cells (numbers are left untouched)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float, Decimal)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    text = str(value)
    return "'" + text if text.startswith(_DANGEROUS_PREFIXES) else text


def csv_response(rows, filename):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    if rows:
        columns = list(rows[0].keys())
        writer.writerow(columns)
        for row in rows:
            writer.writerow([csv_safe(row.get(column)) for column in columns])
    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response

from django_filters import rest_framework as filters

from apps.core.constants import Role

from .models import MechanicalExpense, MechanicalIssue


class CharInFilter(filters.BaseInFilter, filters.CharFilter):
    pass


class IssueFilter(filters.FilterSet):
    date_from = filters.DateFilter(field_name="created_at", lookup_expr="date__gte")
    date_to = filters.DateFilter(field_name="created_at", lookup_expr="date__lte")
    driver = filters.NumberFilter(field_name="trip__driver_id")
    # Filter issues by the state of their current (newest) expense; used by the mobile expense screens.
    expense_status = filters.ChoiceFilter(
        choices=MechanicalExpense.Status.choices, method="filter_expense_status")
    expense_stage = CharInFilter(method="filter_expense_stage", help_text="Comma separated expense stages.")

    class Meta:
        model = MechanicalIssue
        fields = ["trip", "status", "severity", "category"]


    def _current(self, queryset):
        return MechanicalExpense.objects.filter(revisions__isnull=True)

    def filter_expense_status(self, queryset, name, value):
        return queryset.filter(pk__in=self._current(queryset).filter(status=value).values("issue_id"))

    def filter_expense_stage(self, queryset, name, value):
        return queryset.filter(pk__in=self._current(queryset).filter(stage__in=value).values("issue_id"))


class ExpenseFilter(filters.FilterSet):
    date_from = filters.DateFilter(field_name="expense_date", lookup_expr="gte")
    date_to = filters.DateFilter(field_name="expense_date", lookup_expr="lte")
    amount_min = filters.NumberFilter(field_name="amount", lookup_expr="gte")
    amount_max = filters.NumberFilter(field_name="amount", lookup_expr="lte")
    driver = filters.NumberFilter(field_name="trip__driver_id")
    awaiting_my_action = filters.BooleanFilter(
        method="filter_awaiting",
        help_text="Supervisor: to verify or submit. Manager: to approve or reject. Driver: rejected, needs resubmission.",
    )

    class Meta:
        model = MechanicalExpense
        fields = ["status", "stage", "trip", "issue", "mechanic"]

    def filter_awaiting(self, queryset, name, value):
        role = self.request.user.role
        pending = MechanicalExpense.Status.PENDING
        if role == Role.SUPERVISOR:
            match = queryset.filter(status=pending, stage__in=[
                MechanicalExpense.Stage.DRIVER_SUBMITTED, MechanicalExpense.Stage.SUPERVISOR_VERIFIED])
        elif role == Role.MANAGER:
            match = queryset.filter(status=pending, stage=MechanicalExpense.Stage.SUBMITTED_TO_MANAGER)
        elif role == Role.DRIVER:
            match = queryset.filter(status__in=(MechanicalExpense.Status.REJECTED, MechanicalExpense.Status.RETURNED), revisions__isnull=True)
        else:
            match = queryset.none()
        return match if value else queryset.exclude(pk__in=match.values("pk"))

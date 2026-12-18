import mimetypes
import os

from django.db.models import Count, Sum
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.mixins import ActionPermissionMixin
from apps.core.permissions import IsDriver, IsManager, IsSupervisor

from . import services
from .access import expenses_visible_to, issues_visible_to
from .filters import ExpenseFilter, IssueFilter
from .models import ExpenseAttachment, IssueAttachment, MechanicalExpense
from .serializers import (
    AddExpenseFilesSerializer,
    AddIssuePhotosSerializer,
    ExpenseHistorySerializer,
    MechanicalExpenseCreateSerializer,
    MechanicalExpenseResubmitSerializer,
    MechanicalExpenseSerializer,
    MechanicalIssueCreateSerializer,
    MechanicalIssueSerializer,
    MechanicalIssueUpdateSerializer,
    ReasonSerializer,
    RemarksSerializer,
    ResolveIssueSerializer,
)


def _file_response(file_field, original_name):
    if not file_field:
        raise NotFound("This attachment has no file.")
    name = original_name or os.path.basename(file_field.name)
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return FileResponse(file_field.open("rb"), content_type=content_type, filename=name)


class MechanicalIssueViewSet(
    ActionPermissionMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Driver reports and updates mechanical issues; Admin, Manager and the assigned Supervisor view them."""

    filterset_class = IssueFilter
    search_fields = ["description", "location_text", "trip__trip_no", "mechanic_name"]
    ordering_fields = ["created_at", "severity", "status"]
    default_permissions = [IsDriver]
    action_permissions = {
        "list": [IsAuthenticated], "retrieve": [IsAuthenticated],
        "photo_download": [IsAuthenticated],
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return MechanicalIssueSerializer.Meta.model.objects.none()
        return issues_visible_to(self.request.user).select_related(
            "trip", "reported_by", "mechanic"
        ).prefetch_related("photos")

    def get_serializer_class(self):
        return {
            "create": MechanicalIssueCreateSerializer,
            "partial_update": MechanicalIssueUpdateSerializer,
            "update": MechanicalIssueUpdateSerializer,
            "resolve": ResolveIssueSerializer,
            "photos": AddIssuePhotosSerializer,
        }.get(self.action, MechanicalIssueSerializer)

    def _detail(self, issue):
        issue = self.get_queryset().get(pk=issue.pk)
        return Response(MechanicalIssueSerializer(issue, context=self.get_serializer_context()).data)

    @extend_schema(request=MechanicalIssueCreateSerializer, responses={201: MechanicalIssueSerializer})
    def create(self, request):
        serializer = MechanicalIssueCreateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        trip = data.pop("trip")
        issue = services.report_issue(trip, actor=request.user, photos=data.pop("photos", []), **data)
        response = self._detail(issue)
        response.status_code = status.HTTP_201_CREATED
        return response

    @extend_schema(request=MechanicalIssueUpdateSerializer, responses=MechanicalIssueSerializer)
    def partial_update(self, request, pk=None):
        issue = self.get_object()
        serializer = MechanicalIssueUpdateSerializer(issue, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        issue = services.update_issue(issue, actor=request.user, **serializer.validated_data)
        return self._detail(issue)

    @extend_schema(request=ResolveIssueSerializer, responses=MechanicalIssueSerializer)
    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        serializer = ResolveIssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        issue = services.resolve_issue(self.get_object(), actor=request.user, **serializer.validated_data)
        return self._detail(issue)

    @extend_schema(request=AddIssuePhotosSerializer, responses=MechanicalIssueSerializer)
    @action(detail=True, methods=["post"])
    def photos(self, request, pk=None):
        serializer = AddIssuePhotosSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        issue = services.add_issue_photos(
            self.get_object(), actor=request.user, photos=serializer.validated_data["photos"]
        )
        return self._detail(issue)

    @extend_schema(responses={(200, "application/octet-stream"): bytes})
    @action(detail=True, methods=["get"], url_path=r"photos/(?P<photo_id>\d+)/download",
            url_name="photo-download")
    def photo_download(self, request, pk=None, photo_id=None):
        issue = self.get_object()
        photo = get_object_or_404(IssueAttachment, pk=photo_id, issue=issue)
        return _file_response(photo.file, photo.original_filename)


class MechanicalExpenseViewSet(
    ActionPermissionMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Mechanical expenses.

    Driver submits (and resubmits a corrected version after a rejection); the assigned Supervisor verifies
    and submits to the Manager; ONLY a Manager approves or rejects. Admin has read-only access.
    """

    filterset_class = ExpenseFilter
    search_fields = ["repair_details", "bill_number", "mechanic_name", "trip__trip_no"]
    ordering_fields = ["created_at", "amount", "expense_date", "status"]
    default_permissions = [IsDriver]
    action_permissions = {
        "list": [IsAuthenticated], "retrieve": [IsAuthenticated], "history": [IsAuthenticated],
        "attachment_download": [IsAuthenticated], "summary": [IsAuthenticated],
        "verify": [IsSupervisor], "submit_to_manager": [IsSupervisor], "return_to_driver": [IsSupervisor],
        "approve": [IsManager], "reject": [IsManager],
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return MechanicalExpense.objects.none()
        return expenses_visible_to(self.request.user).select_related(
            "trip", "issue", "submitted_by", "verified_by", "decided_by", "mechanic"
        ).prefetch_related("attachments", "revisions")

    def get_serializer_class(self):
        return {
            "create": MechanicalExpenseCreateSerializer,
            "resubmit": MechanicalExpenseResubmitSerializer,
            "add_files": AddExpenseFilesSerializer,
            "verify": RemarksSerializer, "submit_to_manager": RemarksSerializer, "approve": RemarksSerializer,
            "reject": ReasonSerializer, "return_to_driver": ReasonSerializer,
            "history": ExpenseHistorySerializer,
        }.get(self.action, MechanicalExpenseSerializer)

    def _detail(self, expense, code=status.HTTP_200_OK):
        expense = self.get_queryset().get(pk=expense.pk)
        return Response(MechanicalExpenseSerializer(expense, context=self.get_serializer_context()).data, status=code)

    # ---- driver
    @extend_schema(request=MechanicalExpenseCreateSerializer, responses={201: MechanicalExpenseSerializer})
    def create(self, request):
        serializer = MechanicalExpenseCreateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        issue = data.pop("issue")
        expense = services.submit_expense(
            issue, actor=request.user, bill=data.pop("bill"), photos=data.pop("photos", []), **data
        )
        return self._detail(expense, status.HTTP_201_CREATED)

    @extend_schema(request=MechanicalExpenseResubmitSerializer, responses={201: MechanicalExpenseSerializer})
    @action(detail=True, methods=["post"])
    def resubmit(self, request, pk=None):
        serializer = MechanicalExpenseResubmitSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        new = services.resubmit_expense(
            self.get_object(), actor=request.user, bill=data.pop("bill", None),
            photos=data.pop("photos", []), **data
        )
        return self._detail(new, status.HTTP_201_CREATED)

    @extend_schema(request=AddExpenseFilesSerializer, responses=MechanicalExpenseSerializer)
    @action(detail=True, methods=["post"], url_path="attachments", url_name="add-files")
    def add_files(self, request, pk=None):
        serializer = AddExpenseFilesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        expense = services.add_expense_attachments(
            self.get_object(), actor=request.user, files=serializer.validated_data["files"],
            kind=serializer.validated_data["kind"],
        )
        return self._detail(expense)

    # ---- supervisor
    @extend_schema(request=RemarksSerializer, responses=MechanicalExpenseSerializer)
    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        serializer = RemarksSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._detail(services.verify_expense(self.get_object(), actor=request.user, **serializer.validated_data))

    @extend_schema(request=RemarksSerializer, responses=MechanicalExpenseSerializer)
    @action(detail=True, methods=["post"], url_path="submit-to-manager")
    def submit_to_manager(self, request, pk=None):
        serializer = RemarksSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._detail(services.submit_to_manager(self.get_object(), actor=request.user, **serializer.validated_data))

    @extend_schema(request=ReasonSerializer, responses=MechanicalExpenseSerializer)
    @action(detail=True, methods=["post"], url_path="return-to-driver")
    def return_to_driver(self, request, pk=None):
        serializer = ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._detail(services.return_expense_to_driver(
            self.get_object(), actor=request.user, **serializer.validated_data))

    # ---- manager (the ONLY decision makers)
    @extend_schema(request=RemarksSerializer, responses=MechanicalExpenseSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        serializer = RemarksSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._detail(services.approve_expense(self.get_object(), actor=request.user, **serializer.validated_data))

    @extend_schema(request=ReasonSerializer, responses=MechanicalExpenseSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        serializer = ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self._detail(services.reject_expense(self.get_object(), actor=request.user, **serializer.validated_data))

    # ---- read-only extras
    @extend_schema(responses=ExpenseHistorySerializer(many=True))
    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        expense = self.get_object()
        return Response(ExpenseHistorySerializer(expense.history.select_related("actor"), many=True).data)

    @extend_schema(responses={(200, "application/octet-stream"): bytes})
    @action(detail=True, methods=["get"], url_path=r"attachments/(?P<attachment_id>\d+)/download",
            url_name="attachment-download")
    def attachment_download(self, request, pk=None, attachment_id=None):
        expense = self.get_object()
        attachment = get_object_or_404(ExpenseAttachment, pk=attachment_id, expense=expense)
        return _file_response(attachment.file, attachment.original_filename)

    @extend_schema(responses={200: None})
    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Counts and totals per status for the filtered expenses the caller may see."""
        rows = self.filter_queryset(expenses_visible_to(request.user)).order_by().values("status").annotate(
            count=Count("id"), total=Sum("amount")
        )
        result = {s: {"count": 0, "total": "0.00"} for s in MechanicalExpense.Status.values}
        for row in rows:
            result[row["status"]] = {"count": row["count"], "total": f"{row['total']:.2f}"}
        return Response(result)

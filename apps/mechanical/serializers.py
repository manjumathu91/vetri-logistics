from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.urls import reverse
from django.utils import timezone
from rest_framework import serializers

from apps.core.validators import validate_photo, validate_upload
from apps.mechanics.models import Mechanic
from apps.trips.access import trips_visible_to
from apps.trips.models import Trip

from .access import issues_visible_to
from .models import (
    MAX_PHOTOS,
    ExpenseApprovalHistory,
    ExpenseAttachment,
    IssueAttachment,
    MechanicalExpense,
    MechanicalIssue,
)


def _person(user):
    return (user.get_full_name() or user.username) if user else None


def _abs(request, path):
    return request.build_absolute_uri(path) if request else path


def _run(validator, file):
    try:
        validator(file)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))


def photo_list_field(required=False):
    return serializers.ListField(
        child=serializers.FileField(), required=required, allow_empty=not required, max_length=MAX_PHOTOS,
        write_only=True,
    )


def check_photos(files):
    for photo in files:
        _run(validate_photo, photo)
    return files


# ================================================================= issues
class IssuePhotoSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = IssueAttachment
        fields = ["id", "original_filename", "download_url", "created_at"]
        read_only_fields = fields

    def get_download_url(self, obj) -> str:
        path = reverse("mechanical-issue-photo-download", kwargs={"pk": obj.issue_id, "photo_id": obj.pk})
        return _abs(self.context.get("request"), path)


class MechanicalIssueSerializer(serializers.ModelSerializer):
    trip_no = serializers.CharField(source="trip.trip_no", read_only=True)
    reported_by_name = serializers.SerializerMethodField()
    category_display = serializers.CharField(source="get_category_display", read_only=True)
    severity_display = serializers.CharField(source="get_severity_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    mechanic_directory_name = serializers.CharField(source="mechanic.name", read_only=True, default=None)
    photos = IssuePhotoSerializer(many=True, read_only=True)
    expenses_count = serializers.SerializerMethodField()
    vehicle_registration = serializers.CharField(source="trip.vehicle.registration_number", read_only=True)
    current_expense = serializers.SerializerMethodField()

    class Meta:
        model = MechanicalIssue
        fields = [
            "id", "trip", "trip_no", "vehicle_registration", "current_expense", "reported_by", "reported_by_name", "category", "category_display",
            "severity", "severity_display", "description", "location_text", "odometer_km", "mechanic",
            "mechanic_directory_name", "mechanic_name", "mechanic_phone", "status", "status_display",
            "repair_details", "resolved_at", "photos", "expenses_count", "created_at", "updated_at",
        ]
        read_only_fields = fields

    def get_reported_by_name(self, obj) -> str:
        return _person(obj.reported_by)

    def get_expenses_count(self, obj) -> int:
        return obj.expenses.count()

    def get_current_expense(self, obj):
        """The newest version of this issue's expense (the one nobody has superseded), or null."""
        expense = obj.expenses.filter(revisions__isnull=True).order_by("-created_at", "-id").first()
        if expense is None:
            return None
        return MechanicalExpenseSerializer(expense, context=self.context).data


class _MechanicFieldsMixin:
    def validate_mechanic_name(self, value):
        return value.strip()


class MechanicalIssueCreateSerializer(_MechanicFieldsMixin, serializers.ModelSerializer):
    trip = serializers.PrimaryKeyRelatedField(queryset=Trip.objects.none())
    mechanic = serializers.PrimaryKeyRelatedField(
        queryset=Mechanic.objects.filter(is_active=True), required=False, allow_null=True
    )
    description = serializers.CharField(min_length=5, max_length=3000)
    photos = photo_list_field()

    class Meta:
        model = MechanicalIssue
        fields = ["trip", "category", "severity", "description", "location_text", "odometer_km",
                  "mechanic", "mechanic_name", "mechanic_phone", "photos"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None:
            self.fields["trip"].queryset = trips_visible_to(request.user)

    def validate_photos(self, files):
        return check_photos(files)

    def validate(self, attrs):
        trip, km = attrs["trip"], attrs.get("odometer_km")
        if km is not None and km < trip.vehicle.current_odometer_km:
            raise serializers.ValidationError(
                {"odometer_km": f"Cannot be lower than the last recorded reading ({trip.vehicle.current_odometer_km} km)."}
            )
        return attrs


class MechanicalIssueUpdateSerializer(_MechanicFieldsMixin, serializers.ModelSerializer):
    status = serializers.ChoiceField(
        choices=[MechanicalIssue.Status.REPORTED, MechanicalIssue.Status.UNDER_REPAIR], required=False
    )
    mechanic = serializers.PrimaryKeyRelatedField(
        queryset=Mechanic.objects.filter(is_active=True), required=False, allow_null=True
    )

    class Meta:
        model = MechanicalIssue
        fields = ["severity", "description", "location_text", "mechanic", "mechanic_name",
                  "mechanic_phone", "repair_details", "status"]

    def validate_description(self, value):
        if len(value.strip()) < 5:
            raise serializers.ValidationError("Describe the problem in at least 5 characters.")
        return value.strip()


class ResolveIssueSerializer(serializers.Serializer):
    repair_details = serializers.CharField(min_length=5, max_length=3000)


class AddIssuePhotosSerializer(serializers.Serializer):
    photos = serializers.ListField(
        child=serializers.FileField(), allow_empty=False, max_length=MAX_PHOTOS, write_only=True
    )

    def validate_photos(self, files):
        return check_photos(files)


# ================================================================= expenses
class ExpenseAttachmentSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = ExpenseAttachment
        fields = ["id", "kind", "original_filename", "download_url", "created_at"]
        read_only_fields = fields

    def get_download_url(self, obj) -> str:
        path = reverse("mechanical-expense-attachment-download",
                       kwargs={"pk": obj.expense_id, "attachment_id": obj.pk})
        return _abs(self.context.get("request"), path)


class ExpenseHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    actor_role = serializers.CharField(source="actor.role", read_only=True, default=None)

    class Meta:
        model = ExpenseApprovalHistory
        fields = ["id", "action", "status_after", "stage_after", "actor", "actor_name", "actor_role",
                  "reason", "created_at"]
        read_only_fields = fields

    def get_actor_name(self, obj) -> str | None:
        return _person(obj.actor)


class MechanicalExpenseSerializer(serializers.ModelSerializer):
    trip_no = serializers.CharField(source="trip.trip_no", read_only=True)
    issue_category = serializers.CharField(source="issue.category", read_only=True)
    submitted_by_name = serializers.SerializerMethodField()
    verified_by_name = serializers.SerializerMethodField()
    decided_by_name = serializers.SerializerMethodField()
    mechanic_directory_name = serializers.CharField(source="mechanic.name", read_only=True, default=None)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    stage_display = serializers.CharField(source="get_stage_display", read_only=True)
    next_action_by = serializers.SerializerMethodField()
    has_newer_version = serializers.SerializerMethodField()
    attachments = ExpenseAttachmentSerializer(many=True, read_only=True)

    class Meta:
        model = MechanicalExpense
        fields = [
            "id", "issue", "issue_category", "trip", "trip_no", "submitted_by", "submitted_by_name",
            "mechanic", "mechanic_directory_name", "mechanic_name", "repair_details", "amount",
            "expense_date", "bill_number", "status", "status_display", "stage", "stage_display",
            "next_action_by", "version", "previous", "has_newer_version", "verified_by",
            "verified_by_name", "verified_at", "verification_remarks", "submitted_to_manager_at",
            "decided_by", "decided_by_name", "decided_at", "decision_remarks", "attachments",
            "created_at", "updated_at",
        ]
        read_only_fields = fields

    def get_submitted_by_name(self, obj) -> str:
        return _person(obj.submitted_by)

    def get_verified_by_name(self, obj) -> str | None:
        return _person(obj.verified_by)

    def get_decided_by_name(self, obj) -> str | None:
        return _person(obj.decided_by)

    def get_has_newer_version(self, obj) -> bool:
        return obj.revisions.exists()

    def get_next_action_by(self, obj) -> str | None:
        if obj.status == MechanicalExpense.Status.APPROVED:
            return None
        if obj.status in (MechanicalExpense.Status.REJECTED, MechanicalExpense.Status.RETURNED):
            return None if obj.revisions.exists() else "DRIVER"
        return "MANAGER" if obj.stage == MechanicalExpense.Stage.SUBMITTED_TO_MANAGER else "SUPERVISOR"


class _ExpenseFieldsMixin:
    def validate_amount(self, value):
        if value <= Decimal("0"):
            raise serializers.ValidationError("Amount must be greater than zero.")
        return value

    def validate_expense_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Cannot be in the future.")
        return value

    def validate_repair_details(self, value):
        if len(value.strip()) < 5:
            raise serializers.ValidationError("Describe the repair in at least 5 characters.")
        return value.strip()

    def validate_bill_number(self, value):
        return value.strip()

    def validate_photos(self, files):
        return check_photos(files)

    def validate_bill(self, value):
        _run(validate_upload, value)
        return value


class MechanicalExpenseCreateSerializer(_ExpenseFieldsMixin, serializers.ModelSerializer):
    issue = serializers.PrimaryKeyRelatedField(queryset=MechanicalIssue.objects.none())
    mechanic = serializers.PrimaryKeyRelatedField(
        queryset=Mechanic.objects.filter(is_active=True), required=False, allow_null=True
    )
    bill = serializers.FileField(write_only=True)
    photos = photo_list_field()

    class Meta:
        model = MechanicalExpense
        fields = ["issue", "repair_details", "amount", "expense_date", "bill_number", "mechanic",
                  "mechanic_name", "bill", "photos"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None:
            self.fields["issue"].queryset = issues_visible_to(request.user)


class MechanicalExpenseResubmitSerializer(_ExpenseFieldsMixin, serializers.ModelSerializer):
    """Every field is optional: anything left out is copied from the rejected expense."""

    mechanic = serializers.PrimaryKeyRelatedField(
        queryset=Mechanic.objects.filter(is_active=True), required=False, allow_null=True
    )
    bill = serializers.FileField(write_only=True, required=False)
    photos = photo_list_field()

    class Meta:
        model = MechanicalExpense
        fields = ["repair_details", "amount", "expense_date", "bill_number", "mechanic", "mechanic_name",
                  "bill", "photos"]
        extra_kwargs = {"repair_details": {"required": False}, "amount": {"required": False},
                        "expense_date": {"required": False}}


class AddExpenseFilesSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=ExpenseAttachment.Kind.choices)
    files = serializers.ListField(
        child=serializers.FileField(), allow_empty=False, max_length=MAX_PHOTOS, write_only=True
    )

    def validate(self, attrs):
        check = validate_photo if attrs["kind"] == ExpenseAttachment.Kind.PHOTO else validate_upload
        for file in attrs["files"]:
            _run(check, file)
        return attrs


class RemarksSerializer(serializers.Serializer):
    remarks = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=1000)

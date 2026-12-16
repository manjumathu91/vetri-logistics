from django.contrib import admin

from .models import (
    ExpenseApprovalHistory,
    ExpenseAttachment,
    IssueAttachment,
    MechanicalExpense,
    MechanicalIssue,
)


class IssuePhotoInline(admin.TabularInline):
    model = IssueAttachment
    extra = 0


class ExpenseAttachmentInline(admin.TabularInline):
    model = ExpenseAttachment
    extra = 0


class ExpenseHistoryInline(admin.TabularInline):
    model = ExpenseApprovalHistory
    extra = 0
    can_delete = False
    readonly_fields = [f.name for f in ExpenseApprovalHistory._meta.fields]


@admin.register(MechanicalIssue)
class MechanicalIssueAdmin(admin.ModelAdmin):
    list_display = ("id", "trip", "category", "severity", "status", "created_at")
    list_filter = ("category", "severity", "status")
    inlines = [IssuePhotoInline]


@admin.register(MechanicalExpense)
class MechanicalExpenseAdmin(admin.ModelAdmin):
    list_display = ("id", "trip", "amount", "status", "stage", "version", "created_at")
    list_filter = ("status", "stage")
    inlines = [ExpenseAttachmentInline, ExpenseHistoryInline]

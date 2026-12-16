from django.contrib import admin

from .models import Trip, TripApprovalHistory, TripCompletionReport, TripVerification


class HistoryInline(admin.TabularInline):
    model = TripApprovalHistory
    extra = 0
    can_delete = False
    readonly_fields = [f.name for f in TripApprovalHistory._meta.fields]


@admin.register(Trip)
class TripAdmin(admin.ModelAdmin):
    list_display = ("trip_no", "origin", "destination", "status", "supervisor", "driver", "vehicle")
    list_filter = ("status",)
    search_fields = ("trip_no", "origin", "destination", "customer_name")
    inlines = [HistoryInline]


admin.site.register(TripVerification)
admin.site.register(TripCompletionReport)

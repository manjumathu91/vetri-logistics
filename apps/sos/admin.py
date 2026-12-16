from django.contrib import admin

from .models import SOSAction, SOSAlert


class ActionInline(admin.TabularInline):
    model = SOSAction
    extra = 0
    can_delete = False
    readonly_fields = [f.name for f in SOSAction._meta.fields]


@admin.register(SOSAlert)
class SOSAlertAdmin(admin.ModelAdmin):
    list_display = ("id", "category", "status", "driver", "trip", "location_text", "created_at")
    list_filter = ("status", "category")
    search_fields = ("description", "location_text")
    inlines = [ActionInline]

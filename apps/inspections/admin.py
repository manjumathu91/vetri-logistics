from django.contrib import admin

from .models import InspectionPhoto, VehicleInspection


class InspectionPhotoInline(admin.TabularInline):
    model = InspectionPhoto
    extra = 0


@admin.register(VehicleInspection)
class VehicleInspectionAdmin(admin.ModelAdmin):
    list_display = ("id", "vehicle", "inspected_on", "status", "inspector")
    list_filter = ("status",)
    inlines = [InspectionPhotoInline]

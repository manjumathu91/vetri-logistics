from django.contrib import admin

from .models import DriverProfile


@admin.register(DriverProfile)
class DriverProfileAdmin(admin.ModelAdmin):
    list_display = ("employee_code", "user", "license_number", "license_expiry", "status")
    list_filter = ("status", "license_type")
    search_fields = ("employee_code", "license_number", "user__username", "user__first_name")

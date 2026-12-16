from django.contrib import admin

from .models import Vehicle


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("registration_number", "vehicle_type", "status", "insurance_expiry", "fitness_expiry")
    list_filter = ("status", "vehicle_type", "fuel_type")
    search_fields = ("registration_number", "make", "model", "chassis_number")

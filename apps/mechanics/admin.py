from django.contrib import admin

from .models import Mechanic


@admin.register(Mechanic)
class MechanicAdmin(admin.ModelAdmin):
    list_display = ("name", "shop_name", "phone", "city", "is_active")
    list_filter = ("is_active", "city")
    search_fields = ("name", "shop_name", "phone", "specialization")

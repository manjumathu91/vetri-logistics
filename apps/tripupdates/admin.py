from django.contrib import admin

from .models import TripUpdate, TripUpdateAttachment


class AttachmentInline(admin.TabularInline):
    model = TripUpdateAttachment
    extra = 0


@admin.register(TripUpdate)
class TripUpdateAdmin(admin.ModelAdmin):
    list_display = ("trip", "update_type", "location_text", "progress_percent", "created_at")
    list_filter = ("update_type",)
    inlines = [AttachmentInline]

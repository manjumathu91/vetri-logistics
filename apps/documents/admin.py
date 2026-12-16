from django.contrib import admin

from .models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("document_type", "owner_type", "driver", "vehicle", "expiry_date", "is_verified")
    list_filter = ("owner_type", "document_type", "is_verified")

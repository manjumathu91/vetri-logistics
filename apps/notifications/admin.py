from django.contrib import admin

from .models import DeviceToken, Notification, NotificationDelivery


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("event", "recipient", "priority", "is_read", "created_at")
    list_filter = ("event", "priority", "is_read")
    search_fields = ("title", "body", "recipient__username")


@admin.register(NotificationDelivery)
class NotificationDeliveryAdmin(admin.ModelAdmin):
    list_display = ("notification", "channel", "status", "provider", "attempts", "sent_at")
    list_filter = ("channel", "status", "provider")


@admin.register(DeviceToken)
class DeviceTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "platform", "is_active", "last_seen")
    list_filter = ("platform", "is_active")

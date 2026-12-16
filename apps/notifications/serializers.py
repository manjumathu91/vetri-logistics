from rest_framework import serializers

from .models import DeviceToken, Notification, NotificationDelivery


class DeliverySummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationDelivery
        fields = ["channel", "status", "provider", "sent_at"]
        read_only_fields = fields


class NotificationSerializer(serializers.ModelSerializer):
    deliveries = DeliverySummarySerializer(many=True, read_only=True)

    class Meta:
        model = Notification
        fields = ["id", "event", "title", "body", "priority", "data", "related_type", "related_id",
                  "is_read", "read_at", "created_at", "deliveries"]
        read_only_fields = fields


class DeviceTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceToken
        fields = ["id", "token", "platform", "is_active", "last_seen", "created_at"]
        read_only_fields = ["id", "is_active", "last_seen", "created_at"]
        extra_kwargs = {"token": {"validators": []}}  # a known token is re-assigned, not rejected

    def to_internal_value(self, data):
        # The mobile app sends "ios" / "android"; the model stores upper-case choices.
        if hasattr(data, "get") and isinstance(data.get("platform"), str):
            data = {**{k: data[k] for k in data}, "platform": data["platform"].strip().upper()}
        return super().to_internal_value(data)

    def validate_token(self, value):
        value = value.strip()
        if len(value) < 10:
            raise serializers.ValidationError("Device token looks invalid (too short).")
        return value


class UnregisterDeviceSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)


class DeliveryLogSerializer(serializers.ModelSerializer):
    event = serializers.CharField(source="notification.event", read_only=True)
    title = serializers.CharField(source="notification.title", read_only=True)
    recipient = serializers.IntegerField(source="notification.recipient_id", read_only=True)
    recipient_username = serializers.CharField(source="notification.recipient.username", read_only=True)

    class Meta:
        model = NotificationDelivery
        fields = ["id", "notification", "event", "title", "recipient", "recipient_username", "channel",
                  "status", "provider", "attempts", "error", "sent_at", "last_attempt_at", "created_at"]
        read_only_fields = fields

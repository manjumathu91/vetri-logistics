"""Delivery channels. Each channel turns one Notification into a SendResult.

NOTIFICATION_MODE=mock -> nothing leaves the server; result is SENT with provider "mock".
NOTIFICATION_MODE=live -> real providers (FCM push, SMTP/Django email backend, Twilio SMS).
Missing credentials never crash the request: the delivery is recorded as FAILED with the reason.
"""
import base64
import json
import logging
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.mail import send_mail

from .constants import Channel, DeliveryStatus
from .models import DeviceToken

logger = logging.getLogger(__name__)

INVALID_TOKEN_ERRORS = {"UnregisteredError", "SenderIdMismatchError"}
EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"


def is_expo_token(token):
    return token.startswith(("ExponentPushToken[", "ExpoPushToken["))


@dataclass
class SendResult:
    status: str
    provider: str = ""
    error: str = ""


def is_mock_mode():
    return settings.NOTIFICATION_MODE.lower() != "live"


class BaseChannel:
    name = ""

    def send(self, notification) -> SendResult:
        raise NotImplementedError


class PushChannel(BaseChannel):
    name = Channel.PUSH

    def send(self, notification):
        tokens = list(DeviceToken.objects.filter(user=notification.recipient, is_active=True))
        if not tokens:
            return SendResult(DeliveryStatus.SKIPPED, error="No registered device.")
        if is_mock_mode():
            logger.info("[mock push] to user %s (%d device(s)): %s", notification.recipient_id,
                        len(tokens), notification.title)
            return SendResult(DeliveryStatus.SENT, provider="mock")
        expo = [t for t in tokens if is_expo_token(t.token)]
        native = [t for t in tokens if not is_expo_token(t.token)]
        results = []
        if expo:
            results.append(self._send_expo(notification, expo))
        if native:
            results.append(self._send_fcm(notification, native))
        sent = [r for r in results if r.status == DeliveryStatus.SENT]
        if sent:
            errors = "; ".join(r.error for r in results if r.error)[:500]
            return SendResult(DeliveryStatus.SENT, "+".join(r.provider for r in sent), errors)
        return SendResult(
            DeliveryStatus.FAILED, "+".join(r.provider for r in results),
            "; ".join(r.error for r in results if r.error)[:500],
        )

    def _send_expo(self, notification, tokens):
        """Expo push service (the Expo mobile app registers Expo push tokens, not raw FCM tokens)."""
        messages = [{
            "to": token.token, "title": notification.title, "body": notification.body, "sound": "default",
            "data": {"event": notification.event, "notification_id": notification.pk,
                     "related_type": notification.related_type, "related_id": notification.related_id,
                     "priority": notification.priority},
        } for token in tokens]
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if settings.EXPO_ACCESS_TOKEN:
            headers["Authorization"] = f"Bearer {settings.EXPO_ACCESS_TOKEN}"
        request = Request(EXPO_PUSH_URL, data=json.dumps(messages).encode(), method="POST", headers=headers)
        try:
            with urlopen(request, timeout=settings.NOTIFICATION_HTTP_TIMEOUT) as response:
                body = json.loads(response.read() or b"{}")
        except HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300] if hasattr(exc, "read") else ""
            return SendResult(DeliveryStatus.FAILED, "expo", f"HTTP {exc.code}: {detail}")
        except (URLError, TimeoutError, ValueError) as exc:
            return SendResult(DeliveryStatus.FAILED, "expo", f"{type(exc).__name__}: {exc}"[:500])
        sent, errors = 0, []
        tickets = body.get("data") or []
        for token, ticket in zip(tokens, tickets):
            if ticket.get("status") == "ok":
                sent += 1
                continue
            if (ticket.get("details") or {}).get("error") == "DeviceNotRegistered":
                token.is_active = False
                token.save(update_fields=["is_active"])
            errors.append(str(ticket.get("message") or ticket.get("details") or "rejected"))
        if sent:
            return SendResult(DeliveryStatus.SENT, "expo", "; ".join(errors)[:500])
        return SendResult(DeliveryStatus.FAILED, "expo", "; ".join(errors)[:500] or "Expo accepted no message.")

    def _send_fcm(self, notification, tokens):
        path = settings.FCM_CREDENTIALS_FILE
        if not path:
            return SendResult(DeliveryStatus.FAILED, "fcm", "FCM_CREDENTIALS_FILE is not configured.")
        try:
            import firebase_admin
            from firebase_admin import credentials, messaging
        except ImportError:
            return SendResult(
                DeliveryStatus.FAILED, "fcm", "firebase-admin is not installed (pip install firebase-admin)."
            )
        try:
            try:
                firebase_admin.get_app()
            except ValueError:
                firebase_admin.initialize_app(credentials.Certificate(path))
        except Exception as exc:  # bad credentials file etc.
            return SendResult(DeliveryStatus.FAILED, "fcm", f"FCM initialisation failed: {exc}"[:500])

        payload = {k: str(v) for k, v in {
            "event": notification.event, "notification_id": notification.pk,
            "related_type": notification.related_type, "related_id": notification.related_id or "",
            "priority": notification.priority,
        }.items()}
        sent, errors = 0, []
        for token in tokens:
            message = messaging.Message(
                token=token.token,
                notification=messaging.Notification(title=notification.title, body=notification.body),
                data=payload,
            )
            try:
                messaging.send(message)
                sent += 1
            except Exception as exc:
                if type(exc).__name__ in INVALID_TOKEN_ERRORS:
                    token.is_active = False
                    token.save(update_fields=["is_active"])
                errors.append(f"{type(exc).__name__}: {exc}")
        if sent:
            return SendResult(DeliveryStatus.SENT, "fcm", "; ".join(errors)[:500])
        return SendResult(DeliveryStatus.FAILED, "fcm", "; ".join(errors)[:500] or "No device accepted the message.")


class EmailChannel(BaseChannel):
    name = Channel.EMAIL

    def send(self, notification):
        address = notification.recipient.email
        if not address:
            return SendResult(DeliveryStatus.SKIPPED, error="Recipient has no email address.")
        if is_mock_mode():
            logger.info("[mock email] to %s: %s", address, notification.title)
            return SendResult(DeliveryStatus.SENT, provider="mock")
        send_mail(
            subject=f"[Vetri Logistics] {notification.title}",
            message=f"{notification.body}\n\n- Vetri Logistics Management System",
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[address],
            fail_silently=False,
        )
        return SendResult(DeliveryStatus.SENT, provider="email")


class SmsChannel(BaseChannel):
    name = Channel.SMS

    @staticmethod
    def to_e164(phone):
        phone = phone.strip().replace(" ", "")
        if phone.startswith("+"):
            return phone
        digits = phone.lstrip("0")
        if len(digits) == 10:
            return f"{settings.SMS_DEFAULT_COUNTRY_CODE}{digits}"
        return f"+{digits}"

    def send(self, notification):
        phone = notification.recipient.phone
        if not phone:
            return SendResult(DeliveryStatus.SKIPPED, error="Recipient has no phone number.")
        text = f"{notification.title}: {notification.body}"[:320]
        if is_mock_mode():
            logger.info("[mock sms] to %s: %s", phone, text)
            return SendResult(DeliveryStatus.SENT, provider="mock")
        return self._send_twilio(self.to_e164(phone), text)

    def _send_twilio(self, to_number, text):
        sid, token, sender = settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN, settings.TWILIO_FROM_NUMBER
        if not (sid and token and sender):
            return SendResult(
                DeliveryStatus.FAILED, "twilio",
                "Twilio is not configured (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER).",
            )
        url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
        body = urlencode({"To": to_number, "From": sender, "Body": text}).encode()
        auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
        request = Request(url, data=body, method="POST", headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        try:
            with urlopen(request, timeout=settings.NOTIFICATION_HTTP_TIMEOUT) as response:
                status_code = getattr(response, "status", 200)
                if status_code not in (200, 201):
                    return SendResult(DeliveryStatus.FAILED, "twilio", f"Unexpected HTTP status {status_code}.")
                json.loads(response.read() or b"{}")
        except HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300] if hasattr(exc, "read") else ""
            return SendResult(DeliveryStatus.FAILED, "twilio", f"HTTP {exc.code}: {detail}")
        except (URLError, TimeoutError, ValueError) as exc:
            return SendResult(DeliveryStatus.FAILED, "twilio", f"{type(exc).__name__}: {exc}"[:500])
        return SendResult(DeliveryStatus.SENT, "twilio")


CHANNELS = {
    Channel.PUSH: PushChannel(),
    Channel.EMAIL: EmailChannel(),
    Channel.SMS: SmsChannel(),
}


def get_channel(name):
    return CHANNELS[name]

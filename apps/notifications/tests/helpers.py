import types
from unittest.mock import MagicMock

from django.test import override_settings

from apps.notifications.models import DeviceToken


def add_device(user, token=None, platform="ANDROID"):
    return DeviceToken.objects.create(user=user, token=token or f"token-{user.pk}-abcdefghij", platform=platform)


def fake_firebase(send=None):
    """Build fake firebase_admin modules so the real FCM code path runs without the package."""
    state = {"initialised": False, "sent": []}
    firebase, credentials, messaging = (
        types.ModuleType("firebase_admin"),
        types.ModuleType("firebase_admin.credentials"),
        types.ModuleType("firebase_admin.messaging"),
    )

    def get_app():
        if not state["initialised"]:
            raise ValueError("The default Firebase app does not exist.")
        return object()

    def initialize_app(cred):
        state["initialised"] = True
        return object()

    class Notification:
        def __init__(self, title, body):
            self.title, self.body = title, body

    class Message:
        def __init__(self, token, notification, data):
            self.token, self.notification, self.data = token, notification, data

    def default_send(message):
        state["sent"].append(message)
        return "projects/x/messages/1"

    firebase.get_app, firebase.initialize_app = get_app, initialize_app
    firebase.credentials, firebase.messaging = credentials, messaging
    credentials.Certificate = lambda path: path
    messaging.Notification, messaging.Message = Notification, Message
    messaging.send = send or default_send
    modules = {
        "firebase_admin": firebase,
        "firebase_admin.credentials": credentials,
        "firebase_admin.messaging": messaging,
    }
    return modules, state


def fake_urlopen(status=201, body=b'{"sid": "SM123"}'):
    response = MagicMock()
    response.status = status
    response.read.return_value = body
    opener = MagicMock()
    opener.return_value.__enter__.return_value = response
    opener.return_value.__exit__.return_value = False
    return opener


mock_mode = override_settings(NOTIFICATION_MODE="mock")
live_mode = override_settings(NOTIFICATION_MODE="live")

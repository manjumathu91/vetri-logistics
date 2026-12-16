"""Rate limiting. Rates are read from settings on every request (so they can be changed per environment
or overridden in tests). An unset/empty rate means "no limit"."""
from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle


class DynamicRateThrottle(SimpleRateThrottle):
    setting_name = ""

    def get_rate(self):
        return getattr(settings, self.setting_name, None)

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginRateThrottle(DynamicRateThrottle):
    """Slows down password guessing: counted per client IP address on the login endpoint."""

    scope = "login"
    setting_name = "LOGIN_THROTTLE_RATE"


class ApiRateThrottle(DynamicRateThrottle):
    """General per-user limit (per IP for anonymous callers) that stops runaway clients."""

    scope = "api"
    setting_name = "API_THROTTLE_RATE"

    def get_cache_key(self, request, view):
        user = getattr(request, "user", None)
        ident = user.pk if user is not None and user.is_authenticated else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}

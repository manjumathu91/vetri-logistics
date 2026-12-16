from rest_framework.authentication import SessionAuthentication

from apps.core.constants import Role

WEB_ROLES = (Role.ADMIN, Role.MANAGER)


class WebSessionAuthentication(SessionAuthentication):
    """Lets the Admin/Manager web dashboards call the existing REST API with their login session.

    * CSRF is enforced on every unsafe method (SessionAuthentication does this).
    * A session NEVER authenticates a Supervisor or a Driver: they are mobile-only and use JWT. So even a leaked or
      forged session cookie of such an account gives no API access.
    * JWT stays the first authenticator, so the mobile app and every existing client behave exactly as before.
    """

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, _ = result
        if user.role not in WEB_ROLES:
            return None
        return result

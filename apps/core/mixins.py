from rest_framework.permissions import IsAuthenticated

from .permissions import IsAdminOrManager


class ActionPermissionMixin:
    """Per-action permission map for ViewSets.

    action_permissions: {"list": [IsAuthenticated], "verify": [IsStaffRole], ...}
    Any action not listed falls back to default_permissions (Admin or Manager).
    """

    action_permissions: dict = {}
    default_permissions = [IsAdminOrManager]

    def get_permissions(self):
        if self.action is None:
            # HTTP method that is not routed for this endpoint: any signed-in user gets a plain
            # 405 Method Not Allowed instead of a misleading 403 (anonymous users still get 401).
            return [IsAuthenticated()]
        classes = self.action_permissions.get(self.action, self.default_permissions)
        return [cls() for cls in classes]


READ_ANY_ROLE = [IsAuthenticated]

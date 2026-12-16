from rest_framework.permissions import BasePermission

from .constants import Role


class HasRole(BasePermission):
    """Grants access only to authenticated, active users whose role is allowed."""

    allowed_roles: tuple = ()
    message = "You do not have permission to perform this action."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.role in self.allowed_roles
        )


def role_required(*roles, name="RoleRequired"):
    return type(name, (HasRole,), {"allowed_roles": tuple(roles)})


IsAdmin = role_required(Role.ADMIN, name="IsAdmin")
IsManager = role_required(Role.MANAGER, name="IsManager")
IsSupervisor = role_required(Role.SUPERVISOR, name="IsSupervisor")
IsDriver = role_required(Role.DRIVER, name="IsDriver")
IsAdminOrManager = role_required(Role.ADMIN, Role.MANAGER, name="IsAdminOrManager")
IsStaffRole = role_required(
    Role.ADMIN, Role.MANAGER, Role.SUPERVISOR, name="IsStaffRole"
)  # every role except Driver

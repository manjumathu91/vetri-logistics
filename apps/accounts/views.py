import logging

from drf_spectacular.utils import extend_schema
from rest_framework import generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.core.constants import Role
from apps.core.permissions import IsAdmin, IsAdminOrManager
from apps.core.throttles import LoginRateThrottle

from . import services
from .models import CustomRole, User
from .serializers import (
    AdminResetPasswordSerializer,
    ChangePasswordSerializer,
    LoginSerializer,
    LogoutSerializer,
    MeUpdateSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)


logger = logging.getLogger("vetri.security")


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [LoginRateThrottle]  # brute-force protection (LOGIN_THROTTLE_RATE)

    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except AuthenticationFailed:
            data = request.data if hasattr(request.data, "get") else {}
            phone = str(data.get("phone", "") or "")
            who = f"phone=***{phone[-4:]}" if phone else f"username={str(data.get('username', ''))[:150]!r}"
            logger.warning("Failed login for %s from ip=%s", who, request.META.get("REMOTE_ADDR"))
            raise


class RefreshView(TokenRefreshView):
    permission_classes = [AllowAny]
    authentication_classes: list = []


class LogoutView(generics.GenericAPIView):
    serializer_class = LogoutSerializer

    @extend_schema(responses={204: None})
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data["refresh"])
        except TokenError:
            raise ValidationError({"refresh": ["Invalid, expired or already used refresh token."]})
        if str(token.get("user_id")) != str(request.user.pk):
            raise PermissionDenied("This refresh token does not belong to you.")
        token.blacklist()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(generics.RetrieveUpdateAPIView):
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return self.request.user

    def get_serializer_class(self):
        return MeUpdateSerializer if self.request.method == "PATCH" else UserSerializer

    @extend_schema(request=MeUpdateSerializer, responses=UserSerializer)
    def partial_update(self, request, *args, **kwargs):
        serializer = MeUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(UserSerializer(request.user).data)


class ChangePasswordView(generics.GenericAPIView):
    serializer_class = ChangePasswordSerializer

    @extend_schema(responses={200: None})
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.set_password(request.user, serializer.validated_data["new_password"])
        return Response({"detail": "Password changed. Please log in again on all devices."})


class UserViewSet(viewsets.ModelViewSet):
    """User management. DELETE deactivates (users are never hard-deleted).

    Admin: all accounts. Manager: ONLY Driver and Supervisor accounts - a Manager can never see, create, edit,
    deactivate or reset the password of an Admin or Manager account, and can never grant either role."""

    permission_classes = [IsAdminOrManager]
    queryset = User.objects.all().order_by("id")
    MANAGER_ROLES = (Role.DRIVER, Role.SUPERVISOR)

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.user.role == Role.MANAGER:
            qs = qs.filter(role__in=self.MANAGER_ROLES)
        return qs

    def _check_role_grant(self, request, role):
        """`role` is the base role asked for. A custom role is checked by its base role, so a Manager can never
        hand out a custom role that carries Admin or Manager access."""
        data = request.data if hasattr(request.data, "get") else {}
        cr_id = data.get("custom_role")
        if cr_id not in (None, ""):
            cr = CustomRole.objects.filter(pk=cr_id).first()
            role = cr.base_role if cr else role
        if request.user.role == Role.MANAGER and role is not None and role not in self.MANAGER_ROLES:
            raise PermissionDenied("Managers can only manage Driver and Supervisor accounts.")
    filterset_fields = ["role", "custom_role", "is_active"]
    search_fields = ["username", "email", "first_name", "last_name", "phone"]
    ordering_fields = ["id", "username", "date_joined", "role"]

    def get_serializer_class(self):
        if self.action == "create":
            return UserCreateSerializer
        if self.action in ("update", "partial_update"):
            return UserUpdateSerializer
        if self.action == "reset_password":
            return AdminResetPasswordSerializer
        return UserSerializer

    @extend_schema(request=UserCreateSerializer, responses={201: UserSerializer})
    def create(self, request, *args, **kwargs):
        self._check_role_grant(request, request.data.get("role") if hasattr(request.data, "get") else None)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=UserUpdateSerializer, responses=UserSerializer)
    def update(self, request, *args, **kwargs):
        self._check_role_grant(request, request.data.get("role") if hasattr(request.data, "get") else None)
        instance = self.get_object()
        serializer = self.get_serializer(
            instance, data=request.data, partial=kwargs.pop("partial", False)
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(UserSerializer(instance).data)

    @extend_schema(responses={204: None})
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.pk == request.user.pk:
            raise ValidationError({"detail": "You cannot deactivate yourself."})
        services.deactivate_user(instance)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=AdminResetPasswordSerializer, responses={200: None})
    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        user = self.get_object()
        serializer = AdminResetPasswordSerializer(
            data=request.data, context={"request": request, "target_user": user}
        )
        serializer.is_valid(raise_exception=True)
        services.set_password(user, serializer.validated_data["new_password"])
        return Response({"detail": "Password reset. The user must log in again."})


class CustomRoleViewSet(viewsets.ModelViewSet):
    """Roles the Admin adds from the dashboard. Everyone staff can read them (to fill the user form);
    only the Admin can create, edit or remove them. A Manager only sees roles based on Driver/Supervisor."""

    queryset = CustomRole.objects.all()
    filterset_fields = ["base_role", "is_active"]
    search_fields = ["name", "description"]

    def get_serializer_class(self):
        from .serializers import CustomRoleSerializer
        return CustomRoleSerializer

    def get_permissions(self):
        return [IsAdminOrManager()] if self.action in ("list", "retrieve") else [IsAdmin()]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.user.role == Role.MANAGER:
            qs = qs.filter(base_role__in=UserViewSet.MANAGER_ROLES, is_active=True)
        return qs

    def destroy(self, request, *args, **kwargs):
        role = self.get_object()
        if role.users.exists():
            role.is_active = False  # people hold it: switch it off instead of deleting
            role.save(update_fields=["is_active"])
        else:
            role.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
